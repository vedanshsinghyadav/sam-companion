"""Authenticated, independently encrypted backup and crash-safe restore (SAM V3 M6 Stage E).

Design invariants:
- Every backup uses a fresh random 256-bit `snapshot_dek` wrapped with
  `scrypt(N=32768, r=8, p=1)` + `AES-256-GCM` in `backup_key.envelope`.
- The live DPAPI DEK is NEVER reused or extracted into backup files.
- `manifest.hmac` (`HMAC-SHA256` with HKDF `BIK`) is verified in constant time
  BEFORE trusting ANY field in `manifest.json`.
- Snapshots are built in `.staging-<backup_id>/` and atomically published only
  after integrity, generation, ID/HMAC correspondence, and hash checks pass.
- Retention pruning keeps the latest `retain` (default 5) VALID snapshots and
  NEVER deletes the last valid recoverable snapshot.
- Destructive `restore_backup()` requires exact confirmation phrase
  `"RESTORE SAM MEMORY"`, validates completely before touching live files,
  stages on the same volume, preserves `.prev.restore.*` rollback files until
  reopened & verified, and never depends on the current live DEK or live files.
- `.prev.restore.journal.json` records whether an interrupted restore must be
  rolled back ("started") or only needs its cleanup finished ("committed").
- Verification works on a scratch copy, so a published backup is never modified.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sam.core.config import atomic_write_json
from sam.memory.crypto import (
    ENVELOPE_FORMAT_VERSION,
    KEY_SIZE_BYTES,
    SCRYPT_DEFAULT_N,
    SCRYPT_DEFAULT_P,
    SCRYPT_DEFAULT_R,
    DPAPIProtector,
    EncryptedPayload,
    KeyManager,
    compute_hmac,
    create_backup_key_envelope,
    decrypt_aead,
    derive_backup_manifest_key,
    derive_memory_keys,
    encrypt_aead,
    generate_dek,
    require_hmac,
    restrict_envelope_permissions,
    unwrap_backup_dek,
    validate_new_backup_passphrase,
    verify_hmac,
)
from sam.memory.database import MemoryDatabase
from sam.memory.embeddings import EmbeddingProvider
from sam.memory.errors import (
    MemoryBackupError,
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryValidationError,
)
from sam.memory.fs_safety import (
    assert_no_reparse_point,
    ensure_safe_child_path,
    is_reparse_point_or_symlink,
    safe_rmtree_validated,
)
from sam.memory.vector_index import VectorIndex

logger = logging.getLogger("sam.memory.backup")

BACKUP_MANIFEST_FORMAT_VERSION = 1
BACKUP_KEY_ENVELOPE_FILENAME = "backup_key.envelope"
BACKUP_MANIFEST_FILENAME = "manifest.json"
BACKUP_MANIFEST_HMAC_FILENAME = "manifest.hmac"
BACKUP_PRIMARY_FILENAME = "memory.sqlite"
BACKUP_VECTOR_FILENAME = "vector_index.sqlite"
RESTORE_STAGING_DIRNAME = "restore_staging"
STAGING_PREFIX = ".staging-"
PREV_RESTORE_PREFIX = ".prev.restore."
RESTORE_JOURNAL_FILENAME = f"{PREV_RESTORE_PREFIX}journal.json"
DEFAULT_BACKUP_RETENTION = 5

RESTORE_CONFIRMATION_PHRASE = "RESTORE SAM MEMORY"
ROLLBACK_RESTORE_CONFIRMATION_PHRASE = "ROLLBACK SAM RESTORE"

_REQUIRED_BACKUP_FILES: tuple[str, ...] = (
    BACKUP_PRIMARY_FILENAME,
    BACKUP_VECTOR_FILENAME,
    BACKUP_KEY_ENVELOPE_FILENAME,
    BACKUP_MANIFEST_FILENAME,
    BACKUP_MANIFEST_HMAC_FILENAME,
)

# Live files replaced by a restore. Order matters: the primary DB is moved aside first.
_RESTORE_LIVE_FILES: tuple[str, ...] = (
    BACKUP_PRIMARY_FILENAME,
    BACKUP_VECTOR_FILENAME,
    "key.envelope",
)

CrashHook = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class BackupResult:
    """Result of publishing a verified, independently encrypted backup snapshot."""

    backup_id: str
    backup_dir: Path
    primary_record_count: int
    vector_record_count: int
    primary_generation_id: int
    vector_generation_id: int
    pruned_backup_ids: tuple[str, ...]
    # Damaged records that could not be included; older backups may still hold them.
    skipped_unreadable_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BackupVerification:
    """Result of full read-only backup verification."""

    ok: bool
    backup_id: str
    primary_schema_version: int
    vector_schema_version: int
    primary_generation_id: int
    vector_generation_id: int
    primary_record_count: int
    vector_record_count: int
    snapshot_key_version: int


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """Result of a verified, crash-safe restore into the live memory directory."""

    backup_id: str
    restored_primary_count: int
    restored_vector_count: int
    active_key_version: int


class _SnapshotKeyManager:
    """Internal single-DEK adapter used ONLY inside backup/verify/restore (never exposes DEK)."""

    def __init__(self, snapshot_dek: bytes, *, key_version: int = 1) -> None:
        if len(snapshot_dek) != KEY_SIZE_BYTES:
            raise MemoryBackupError("Invalid snapshot DEK length.")
        self._kv = key_version
        self._keys = derive_memory_keys(snapshot_dek)

    @property
    def is_unlocked(self) -> bool:
        return True

    @property
    def active_key_version(self) -> int:
        return self._kv

    @property
    def available_key_versions(self) -> tuple[int, ...]:
        return (self._kv,)

    def _check_kv(self, key_version: int) -> None:
        if key_version != self._kv:
            raise MemoryKeyError(f"Snapshot key version {key_version} is not available.")

    def encrypt_content(self, plaintext: bytes, aad: bytes) -> EncryptedPayload:
        return encrypt_aead(self._keys.cek, plaintext, aad)

    def decrypt_content(self, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
        return decrypt_aead(self._keys.cek, nonce, ciphertext, aad)

    def encrypt_vector(self, plaintext: bytes, aad: bytes) -> EncryptedPayload:
        return encrypt_aead(self._keys.vek, plaintext, aad)

    def decrypt_vector(self, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
        return decrypt_aead(self._keys.vek, nonce, ciphertext, aad)

    def compute_integrity_mac(self, data: bytes) -> bytes:
        return compute_hmac(self._keys.ik, data)

    def verify_integrity_mac(self, data: bytes, expected_mac: bytes) -> bool:
        return verify_hmac(self._keys.ik, data, expected_mac)

    def require_integrity_mac(self, data: bytes, expected_mac: bytes) -> None:
        require_hmac(self._keys.ik, data, expected_mac)

    def encrypt_content_with_version(
        self, plaintext: bytes, aad: bytes, key_version: int
    ) -> EncryptedPayload:
        self._check_kv(key_version)
        return self.encrypt_content(plaintext, aad)

    def decrypt_content_with_version(
        self, nonce: bytes, ciphertext: bytes, aad: bytes, key_version: int
    ) -> bytes:
        self._check_kv(key_version)
        return self.decrypt_content(nonce, ciphertext, aad)

    def encrypt_vector_with_version(
        self, plaintext: bytes, aad: bytes, key_version: int
    ) -> EncryptedPayload:
        self._check_kv(key_version)
        return self.encrypt_vector(plaintext, aad)

    def decrypt_vector_with_version(
        self, nonce: bytes, ciphertext: bytes, aad: bytes, key_version: int
    ) -> bytes:
        self._check_kv(key_version)
        return self.decrypt_vector(nonce, ciphertext, aad)

    def compute_integrity_mac_with_version(self, data: bytes, key_version: int) -> bytes:
        self._check_kv(key_version)
        return self.compute_integrity_mac(data)

    def require_integrity_mac_with_version(
        self, data: bytes, expected_mac: bytes, key_version: int
    ) -> None:
        self._check_kv(key_version)
        self.require_integrity_mac(data, expected_mac)


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65_536)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _canonical_json_bytes(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _fsync_file(path: Path) -> None:
    with path.open("r+b") as fh:
        os.fsync(fh.fileno())


def _sidecar_paths(db_path: Path) -> tuple[Path, Path]:
    return (
        db_path.with_name(db_path.name + "-wal"),
        db_path.with_name(db_path.name + "-shm"),
    )


def _remove_file_if_exists(path: Path) -> None:
    if path.exists():
        with contextlib.suppress(OSError):
            path.unlink()


def _generate_backup_id() -> str:
    ts = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S%fZ")
    suffix = secrets.token_hex(4)
    return f"{ts}-{suffix}"


def detect_interrupted_restore(base_dir: Path) -> list[str]:
    """Return sorted names of leftover restore recovery artifacts in `base_dir`."""
    if not base_dir.exists() or not base_dir.is_dir():
        return []
    assert_no_reparse_point(base_dir)
    found: list[str] = []
    for entry in base_dir.iterdir():
        if entry.name == RESTORE_STAGING_DIRNAME or entry.name.startswith(PREV_RESTORE_PREFIX):
            found.append(entry.name)
    found.sort()
    return found


def assert_no_interrupted_restore(base_dir: Path) -> None:
    """Fail closed if any `.prev.restore.*` or `restore_staging/` artifact exists."""
    artifacts = detect_interrupted_restore(base_dir)
    if artifacts:
        raise MemoryBackupError(
            "Interrupted restore artifacts detected; refusing to open memory store until "
            "explicit validated rollback or recovery is completed."
        )


def _read_restore_journal(base_dir: Path) -> dict[str, Any] | None:
    path = base_dir / RESTORE_JOURNAL_FILENAME
    if not path.exists():
        return None
    assert_no_reparse_point(path, check_parents_up_to=base_dir)
    try:
        journal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MemoryBackupError(
            "Restore journal is unreadable; manual inspection required."
        ) from exc
    if not isinstance(journal, dict) or journal.get("phase") not in ("started", "committed"):
        raise MemoryBackupError("Restore journal is invalid; manual inspection required.")
    return journal


def _restore_was_committed(base_dir: Path) -> bool:
    journal = _read_restore_journal(base_dir)
    if journal is not None:
        return bool(journal["phase"] == "committed")
    # v0.3.0 wrote no journal, but both moved files aside and cleaned them up primary-first.
    # Leftovers without the primary therefore mean it had already verified the restore.
    leftovers = [(base_dir / f"{PREV_RESTORE_PREFIX}{n}").exists() for n in _RESTORE_LIVE_FILES]
    all_live = all((base_dir / name).exists() for name in _RESTORE_LIVE_FILES)
    return all_live and not leftovers[0] and any(leftovers)


def finish_committed_restore(base_dir: Path) -> bool:
    """Finish cleanup of an already verified restore; return True if there was one."""
    if not base_dir.is_dir():
        return False
    assert_no_reparse_point(base_dir)
    if not _restore_was_committed(base_dir):
        return False
    for name in detect_interrupted_restore(base_dir):
        if name in (RESTORE_STAGING_DIRNAME, RESTORE_JOURNAL_FILENAME):
            continue
        leftover = base_dir / name
        assert_no_reparse_point(leftover, check_parents_up_to=base_dir)
        _remove_file_if_exists(leftover)
    staging_dir = base_dir / RESTORE_STAGING_DIRNAME
    if staging_dir.exists():
        with contextlib.suppress(MemoryBackupError, OSError):
            safe_rmtree_validated(base_dir, staging_dir)
    # The journal goes last: while anything is left, it marks the live files as the good ones.
    if detect_interrupted_restore(base_dir) == [RESTORE_JOURNAL_FILENAME]:
        _remove_file_if_exists(base_dir / RESTORE_JOURNAL_FILENAME)
    return True


def _put_back_previous_files(base_dir: Path) -> list[str]:
    """Idempotently undo a started restore. Raises OSError if a file is locked."""
    journal = _read_restore_journal(base_dir) or {}
    absent_before = journal.get("absent") or []
    restored: list[str] = []
    for name in _RESTORE_LIVE_FILES:
        live = base_dir / name
        prev = base_dir / f"{PREV_RESTORE_PREFIX}{name}"
        live_wal, live_shm = _sidecar_paths(live)
        prev_wal, _ = _sidecar_paths(prev)
        for path in (live, prev, live_wal, live_shm, prev_wal):
            assert_no_reparse_point(path, check_parents_up_to=base_dir)
        if prev.exists():
            # A WAL left from the replaced DB must never be replayed into the previous one.
            live_wal.unlink(missing_ok=True)
            live_shm.unlink(missing_ok=True)
            os.replace(prev, live)
            restored.append(name)
        elif name in absent_before:
            for path in (live, live_wal, live_shm):
                path.unlink(missing_ok=True)
        if prev_wal.exists():
            os.replace(prev_wal, live_wal)
    return restored


def _clear_rolled_back_artifacts(base_dir: Path) -> None:
    staging_dir = base_dir / RESTORE_STAGING_DIRNAME
    if staging_dir.exists():
        safe_rmtree_validated(base_dir, staging_dir)
    (base_dir / RESTORE_JOURNAL_FILENAME).unlink(missing_ok=True)


def rollback_interrupted_restore(
    base_dir: Path,
    *,
    confirmation: str,
    protector: DPAPIProtector | None = None,
) -> list[str]:
    """Explicitly and idempotently undo an interrupted restore.

    If the restore had already been verified, its cleanup is finished instead and
    an empty list is returned: rolling back then would mix old keys with new data.
    """
    if not isinstance(confirmation, str) or confirmation != ROLLBACK_RESTORE_CONFIRMATION_PHRASE:
        raise MemoryConsentError(
            f"Restore rollback requires exact confirmation phrase: "
            f"'{ROLLBACK_RESTORE_CONFIRMATION_PHRASE}'."
        )
    assert_no_reparse_point(base_dir)
    artifacts = detect_interrupted_restore(base_dir)
    if not artifacts:
        return []

    if finish_committed_restore(base_dir):
        return []

    try:
        restored = _put_back_previous_files(base_dir)
        _clear_rolled_back_artifacts(base_dir)
    except OSError as exc:
        raise MemoryBackupError(
            "Restore rollback hit a file lock; close other SAM processes and run it again."
        ) from exc
    try:
        _verify_rolled_back_store(base_dir, protector)
    except (MemoryKeyError, MemoryDatabaseError, MemoryBackupError, MemoryValidationError) as exc:
        raise MemoryBackupError(
            "Previous files were put back, but they do not open as a healthy store; "
            "restore a verified backup."
        ) from exc
    return restored


def _verify_rolled_back_store(base_dir: Path, protector: DPAPIProtector | None) -> None:
    live_env = base_dir / "key.envelope"
    live_prim = base_dir / BACKUP_PRIMARY_FILENAME
    live_vec = base_dir / BACKUP_VECTOR_FILENAME
    if live_env.exists() and live_prim.exists() and live_vec.exists():
        km = KeyManager(
            live_env,
            protector=protector,
            existing_db_paths=(live_prim, live_vec),
        )
        km.unlock()
        db = MemoryDatabase(live_prim, km)
        conn_meta = sqlite3.connect(str(live_vec), timeout=5.0)
        try:
            meta_rows = dict(
                conn_meta.execute("SELECT meta_key, meta_value FROM vector_meta").fetchall()
            )
        except sqlite3.Error as exc:
            raise MemoryBackupError("Rolled-back vector DB metadata is unreadable.") from exc
        finally:
            conn_meta.close()

        vec = VectorIndex(
            live_vec,
            km,
            provider_id=str(meta_rows.get("provider_id", "sam_local_hashed_ngram")),
            model_id=str(meta_rows.get("model_id", "hashed_ngram_v1")),
            dim=int(meta_rows.get("dim", 256)),
        )
        db.open()
        try:
            vec.open()
            try:
                p_chk = db.integrity_check()
                v_chk = vec.integrity_check()
                if not p_chk["ok"] or not v_chk["ok"]:
                    raise MemoryBackupError("Rolled-back database failed integrity check.")
            finally:
                vec.close()
        finally:
            db.close()


def _is_complete_backup_dir(path: Path) -> bool:
    if is_reparse_point_or_symlink(path):
        return False
    if not path.is_dir() or path.name.startswith(STAGING_PREFIX):
        return False
    for name in _REQUIRED_BACKUP_FILES:
        fp = path / name
        if is_reparse_point_or_symlink(fp) or not fp.is_file():
            return False
    return True


def list_valid_backups(backups_dir: Path) -> list[Path]:
    """Return structurally complete, non-link backup folders ordered oldest -> newest."""
    if not backups_dir.exists() or not backups_dir.is_dir():
        return []
    assert_no_reparse_point(backups_dir)
    candidates = [p for p in backups_dir.iterdir() if _is_complete_backup_dir(p)]
    candidates.sort(key=lambda p: p.name)
    return candidates


def prune_backups(
    backups_dir: Path,
    *,
    retain: int = DEFAULT_BACKUP_RETENTION,
    passphrase: str | None = None,
    expected_model_id: str | None = None,
    expected_dim: int | None = None,
) -> tuple[str, ...]:
    """Prune oldest cryptographically VERIFIED backups beyond `retain`.

    Safety rules:
    - Never prunes anything if `passphrase` is missing or empty.
    - Invalid, tampered, incomplete, or inaccessible backups are skipped and
      never treated as valid retention candidates.
    - Never deletes the last cryptographically verified backup (`retain >= 1`).
    - Re-validates canonical path and reparse points before removing any folder.
    """
    if isinstance(retain, bool) or not isinstance(retain, int) or retain < 1:
        raise MemoryBackupError("Backup retention count must be an integer >= 1.")
    if not isinstance(passphrase, str) or not passphrase:
        return ()
    if not backups_dir.exists() or not backups_dir.is_dir():
        return ()
    assert_no_reparse_point(backups_dir)

    candidates = list_valid_backups(backups_dir)
    verified_valid: list[Path] = []
    for folder in candidates:
        try:
            ver = verify_backup(
                folder,
                passphrase,
                expected_model_id=expected_model_id,
                expected_dim=expected_dim,
            )
            if ver.ok:
                verified_valid.append(folder)
        except (MemoryBackupError, OSError):
            logger.warning("Skipping unverified or inaccessible backup during retention check.")
            continue

    if len(verified_valid) <= retain:
        return ()

    to_remove = verified_valid[: len(verified_valid) - retain]
    removed: list[str] = []
    for folder in to_remove:
        try:
            safe_rmtree_validated(backups_dir, folder)
            removed.append(folder.name)
        except (MemoryBackupError, OSError):
            logger.warning("Failed to prune old verified backup folder safely.")
    return tuple(removed)


def _verify_backup_internal(
    backup_dir: Path,
    passphrase: str,
    *,
    expected_model_id: str | None = None,
    expected_dim: int | None = None,
) -> tuple[BackupVerification, bytes]:
    """Verify a scratch copy of the snapshot and return `(verification, snapshot_dek)`.

    Opening a snapshot runs WAL setup and schema migrations, which would change a
    published backup and break its manifest hashes. Copies stay field-encrypted.
    """
    with tempfile.TemporaryDirectory(
        prefix="sam_verify_", ignore_cleanup_errors=True
    ) as scratch_dir:
        return _verify_backup_in_scratch(
            backup_dir,
            Path(scratch_dir),
            passphrase,
            expected_model_id=expected_model_id,
            expected_dim=expected_dim,
        )


def _stored_schema_version(db_path: Path) -> int | None:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    except sqlite3.Error as exc:
        raise MemoryBackupError("Backup primary DB schema is unreadable.") from exc
    finally:
        conn.close()
    return None if row is None or row[0] is None else int(row[0])


def _verify_backup_in_scratch(
    backup_dir: Path,
    scratch_dir: Path,
    passphrase: str,
    *,
    expected_model_id: str | None,
    expected_dim: int | None,
) -> tuple[BackupVerification, bytes]:
    if not backup_dir.exists() or not backup_dir.is_dir():
        raise MemoryBackupError("Backup directory does not exist.")
    assert_no_reparse_point(backup_dir)

    env_path = backup_dir / BACKUP_KEY_ENVELOPE_FILENAME
    man_path = backup_dir / BACKUP_MANIFEST_FILENAME
    mac_path = backup_dir / BACKUP_MANIFEST_HMAC_FILENAME
    prim_path = backup_dir / BACKUP_PRIMARY_FILENAME
    vec_path = backup_dir / BACKUP_VECTOR_FILENAME

    for required in (env_path, man_path, mac_path, prim_path, vec_path):
        assert_no_reparse_point(required, check_parents_up_to=backup_dir)
        if not required.is_file():
            raise MemoryBackupError(f"Backup missing required file: {required.name}")

    # Step 1-3: Validate envelope + bounded scrypt params, derive KEK, unwrap snapshot DEK.
    try:
        envelope = json.loads(env_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MemoryBackupError("Backup key envelope is unreadable or corrupted.") from exc
    snapshot_dek = unwrap_backup_dek(envelope, passphrase)
    snapshot_kv = int(envelope["key_version"])

    # Step 4: Authenticate manifest HMAC BEFORE trusting any field inside manifest.json!
    try:
        raw_manifest = man_path.read_bytes()
        expected_hex = mac_path.read_text(encoding="utf-8").strip()
        expected_mac = bytes.fromhex(expected_hex)
    except (OSError, ValueError) as exc:
        raise MemoryBackupError("Backup manifest or HMAC file is unreadable/invalid.") from exc

    bik = derive_backup_manifest_key(snapshot_dek)
    actual_mac = hmac.new(bik, raw_manifest, hashlib.sha256).digest()
    if not hmac.compare_digest(actual_mac, expected_mac):
        raise MemoryBackupError("Backup manifest HMAC verification failed (tampered manifest).")

    try:
        manifest = json.loads(raw_manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MemoryBackupError("Authenticated backup manifest is malformed JSON.") from exc

    if not isinstance(manifest, dict):
        raise MemoryBackupError("Authenticated backup manifest root must be an object.")
    if manifest.get("format_version") != BACKUP_MANIFEST_FORMAT_VERSION:
        raise MemoryBackupError("Unsupported backup manifest format version.")
    backup_id = manifest.get("backup_id")
    if backup_id != envelope.get("backup_id"):
        raise MemoryBackupError("Backup ID mismatch between envelope and manifest.")

    # Step 5: Copy both DB snapshots, then verify SHA-256 hashes & sizes of the copies.
    files_meta = manifest.get("files")
    if not isinstance(files_meta, dict):
        raise MemoryBackupError("Backup manifest missing 'files' section.")
    for fname, fpath in ((BACKUP_PRIMARY_FILENAME, prim_path), (BACKUP_VECTOR_FILENAME, vec_path)):
        entry = files_meta.get(fname)
        if not isinstance(entry, dict):
            raise MemoryBackupError(f"Backup manifest missing hash metadata for '{fname}'.")
        scratch_path = scratch_dir / fname
        try:
            shutil.copyfile(fpath, scratch_path)
        except OSError as exc:
            raise MemoryBackupError(f"Could not copy '{fname}' for verification.") from exc
        digest, size = _sha256_file(scratch_path)
        if digest != entry.get("sha256") or size != entry.get("size"):
            raise MemoryBackupError(f"Backup file integrity mismatch for '{fname}'.")

    prim_path = scratch_dir / BACKUP_PRIMARY_FILENAME
    vec_path = scratch_dir / BACKUP_VECTOR_FILENAME

    # Read before opening: opening migrates the copy to the current schema.
    if _stored_schema_version(prim_path) != manifest.get("primary_schema_version"):
        raise MemoryBackupError("Backup primary schema version mismatch.")

    # Step 6-9: Open both copies with snapshot_dek, check integrity/schema/gen/correspondence.
    snap_km = _SnapshotKeyManager(snapshot_dek, key_version=snapshot_kv)
    p_db = MemoryDatabase(prim_path, snap_km)  # type: ignore[arg-type]
    p_db.open()
    try:
        p_chk = p_db.integrity_check()
        if not p_chk["ok"]:
            raise MemoryBackupError("Backup primary DB failed SQLite integrity check.")
        if p_chk["generation_id"] != manifest.get("primary_generation_id"):
            raise MemoryBackupError("Backup primary generation ID mismatch.")
        p_versions = p_db.distinct_key_versions()
        if p_versions and p_versions != {snapshot_kv}:
            raise MemoryBackupError("Backup primary DB contains unexpected key versions.")
        if p_db.pending_delete_ids():
            raise MemoryBackupError("Backup primary DB contains unresolved pending deletions.")

        p_pairs = p_db.list_id_hmac_pairs()
        if len(p_pairs) != manifest.get("primary_record_count"):
            raise MemoryBackupError("Backup primary record count mismatch.")
        for mid in p_pairs:
            p_db.get(mid)

        # Read vector metadata directly if caller did not specify model_id/dim.
        conn_meta = sqlite3.connect(str(vec_path), timeout=5.0)
        try:
            meta_rows = dict(
                conn_meta.execute("SELECT meta_key, meta_value FROM vector_meta").fetchall()
            )
        except sqlite3.Error as exc:
            raise MemoryBackupError("Backup vector DB metadata is unreadable.") from exc
        finally:
            conn_meta.close()

        provider_id = str(meta_rows.get("provider_id", "sam_local_hashed_ngram"))
        model_id = str(meta_rows.get("model_id", "hashed_ngram_v1"))
        dim = int(meta_rows.get("dim", 256))
        if expected_model_id is not None and model_id != expected_model_id:
            raise MemoryBackupError("Backup vector model_id does not match active provider.")
        if expected_dim is not None and dim != expected_dim:
            raise MemoryBackupError("Backup vector dimension does not match active provider.")

        v_db = VectorIndex(
            vec_path,
            snap_km,  # type: ignore[arg-type]
            provider_id=provider_id,
            model_id=model_id,
            dim=dim,
        )
        v_db.open()
        try:
            v_chk = v_db.integrity_check()
            if not v_chk["ok"]:
                raise MemoryBackupError("Backup vector DB failed SQLite integrity check.")
            if v_chk["generation_id"] != manifest.get("vector_generation_id"):
                raise MemoryBackupError("Backup vector generation ID mismatch.")
            v_versions = v_db.distinct_key_versions()
            if v_versions and v_versions != {snapshot_kv}:
                raise MemoryBackupError("Backup vector DB contains unexpected key versions.")
            v_pairs = v_db.list_id_hmac_pairs()
            if len(v_pairs) != manifest.get("vector_record_count"):
                raise MemoryBackupError("Backup vector record count mismatch.")
            if p_pairs != v_pairs:
                raise MemoryBackupError(
                    "Backup primary/vector memory ID and payload_hmac correspondence mismatch."
                )
            for mid, ph in v_pairs.items():
                v_db.get(mid, expected_payload_hmac=ph)

            verification = BackupVerification(
                ok=True,
                backup_id=str(backup_id),
                primary_schema_version=int(manifest["primary_schema_version"]),
                vector_schema_version=int(manifest["vector_schema_version"]),
                primary_generation_id=int(p_chk["generation_id"]),
                vector_generation_id=int(v_chk["generation_id"]),
                primary_record_count=len(p_pairs),
                vector_record_count=len(v_pairs),
                snapshot_key_version=snapshot_kv,
            )
            return verification, snapshot_dek
        finally:
            v_db.close()
    except (
        MemoryDecryptionError,
        MemoryIntegrityError,
        MemoryValidationError,
        MemoryKeyError,
    ) as exc:
        raise MemoryBackupError("Backup snapshot authentication or integrity failed.") from exc
    finally:
        p_db.close()


def verify_backup(
    backup_dir: Path,
    passphrase: str,
    *,
    expected_model_id: str | None = None,
    expected_dim: int | None = None,
) -> BackupVerification:
    """Public read-only backup verification (never exposes raw snapshot DEK)."""
    verification, _ = _verify_backup_internal(
        backup_dir,
        passphrase,
        expected_model_id=expected_model_id,
        expected_dim=expected_dim,
    )
    return verification


def create_backup(
    backups_dir: Path,
    db: MemoryDatabase,
    vectors: VectorIndex,
    embedder: EmbeddingProvider,
    passphrase: str,
    *,
    retain: int = DEFAULT_BACKUP_RETENTION,
    scrypt_n: int = SCRYPT_DEFAULT_N,
    scrypt_r: int = SCRYPT_DEFAULT_R,
    scrypt_p: int = SCRYPT_DEFAULT_P,
    crash_hook: CrashHook | None = None,
) -> BackupResult:
    """Create, verify, and atomically publish an independently encrypted snapshot pair."""
    validate_new_backup_passphrase(passphrase)
    if db.pending_delete_ids():
        raise MemoryBackupError("Pending deletions exist; run reconcile() before backup.")

    # Verify live DB integrity & exact ID/HMAC correspondence before staging.
    p_chk = db.integrity_check()
    v_chk = vectors.integrity_check()
    if not p_chk["ok"] or not v_chk["ok"]:
        raise MemoryBackupError("Live database integrity check failed before backup.")
    active_records, skipped_ids = db.read_active()
    live_p_pairs = db.list_id_hmac_pairs()
    live_v_pairs = vectors.list_id_hmac_pairs()
    for mid in skipped_ids:
        live_p_pairs.pop(mid, None)
        live_v_pairs.pop(mid, None)
    if live_p_pairs != live_v_pairs:
        raise MemoryBackupError(
            "Primary/vector index mismatch; run reconcile() before creating backup."
        )

    backup_id = _generate_backup_id()
    backups_dir.mkdir(parents=True, exist_ok=True)
    assert_no_reparse_point(backups_dir)
    staging_dir = backups_dir / f"{STAGING_PREFIX}{backup_id}"
    final_dir = backups_dir / backup_id
    ensure_safe_child_path(backups_dir, staging_dir, label="backup staging")
    ensure_safe_child_path(backups_dir, final_dir, label="backup destination")
    staging_dir.mkdir(parents=True, exist_ok=False)

    snapshot_dek = generate_dek()
    snap_km = _SnapshotKeyManager(snapshot_dek, key_version=1)

    try:
        # 1. Build independent encrypted primary + vector snapshots under snapshot_dek.
        staged_prim = staging_dir / BACKUP_PRIMARY_FILENAME
        staged_vec = staging_dir / BACKUP_VECTOR_FILENAME
        s_db = MemoryDatabase(staged_prim, snap_km)  # type: ignore[arg-type]
        s_vec = VectorIndex(
            staged_vec,
            snap_km,  # type: ignore[arg-type]
            provider_id=vectors.provider_id,
            model_id=vectors.model_id,
            dim=vectors.dim,
        )
        s_db.open()
        s_vec.open()
        try:
            for rec in sorted(active_records, key=lambda r: r.memory_id):
                new_rec = s_db.create(
                    rec.payload,
                    tier=rec.tier,
                    importance=rec.importance,
                    retention_policy=rec.retention_policy,
                    expires_at=rec.expires_at,
                    user_approved=rec.user_approved,
                    privacy_level=rec.privacy_level,
                    memory_id=rec.memory_id,
                    reject_secret_like=False,
                    created_at=rec.created_at,
                    updated_at=rec.updated_at,
                )
                vec = vectors.get(rec.memory_id, expected_payload_hmac=rec.payload_hmac)
                s_vec.insert(
                    rec.memory_id,
                    vec,
                    payload_hmac=new_rec.payload_hmac,
                    model_id=embedder.model_id,
                    dim=embedder.dim,
                )
            for rec in active_records:
                for rel in db.get_relations(rec.memory_id):
                    if rel["source_id"] == rec.memory_id and rel["target_id"] in live_p_pairs:
                        s_db.add_relation(
                            rel["source_id"],
                            rel["target_id"],
                            rel["relation_type"],
                            created_at=rel["created_at"],
                        )
            s_db.checkpoint()
            s_vec.checkpoint()
            p_info = s_db.integrity_check()
            v_info = s_vec.integrity_check()
            s_p_count = len(s_db.list_id_hmac_pairs())
            s_v_count = len(s_vec.list_id_hmac_pairs())
        finally:
            s_vec.close()
            s_db.close()

        for sc in (*_sidecar_paths(staged_prim), *_sidecar_paths(staged_vec)):
            _remove_file_if_exists(sc)
        _fsync_file(staged_prim)
        _fsync_file(staged_vec)

        if crash_hook is not None:
            crash_hook("SNAPSHOT_BUILT")

        # 2. Wrap independent snapshot_dek using validated scrypt + AES-256-GCM.
        env_payload = create_backup_key_envelope(
            snapshot_dek,
            passphrase,
            backup_id=backup_id,
            key_version=1,
            n=scrypt_n,
            r=scrypt_r,
            p=scrypt_p,
        )
        atomic_write_json(staging_dir / BACKUP_KEY_ENVELOPE_FILENAME, env_payload)
        restrict_envelope_permissions(staging_dir / BACKUP_KEY_ENVELOPE_FILENAME)

        # 3. Write canonical manifest.json + authenticated manifest.hmac (BIK).
        p_sha, p_size = _sha256_file(staged_prim)
        v_sha, v_size = _sha256_file(staged_vec)
        manifest: dict[str, Any] = {
            "format_version": BACKUP_MANIFEST_FORMAT_VERSION,
            "backup_id": backup_id,
            "created_at": datetime.now(tz=UTC).isoformat(),
            "snapshot_key_version": 1,
            "primary_schema_version": int(p_info["schema_version"]),
            "vector_schema_version": 1,
            "primary_generation_id": int(p_info["generation_id"]),
            "vector_generation_id": int(v_info["generation_id"]),
            "primary_record_count": s_p_count,
            "vector_record_count": s_v_count,
            "skipped_unreadable_count": len(skipped_ids),
            "files": {
                BACKUP_PRIMARY_FILENAME: {"sha256": p_sha, "size": p_size},
                BACKUP_VECTOR_FILENAME: {"sha256": v_sha, "size": v_size},
            },
        }
        raw_manifest = _canonical_json_bytes(manifest)
        man_path = staging_dir / BACKUP_MANIFEST_FILENAME
        man_path.write_bytes(raw_manifest)
        _fsync_file(man_path)

        bik = derive_backup_manifest_key(snapshot_dek)
        man_hmac = hmac.new(bik, raw_manifest, hashlib.sha256).hexdigest()
        hmac_path = staging_dir / BACKUP_MANIFEST_HMAC_FILENAME
        hmac_path.write_text(man_hmac, encoding="utf-8")
        _fsync_file(hmac_path)

        # 4. Self-verify staged folder BEFORE atomic publish.
        verify_backup(
            staging_dir,
            passphrase,
            expected_model_id=vectors.model_id,
            expected_dim=vectors.dim,
        )

        if crash_hook is not None:
            crash_hook("BEFORE_PUBLISH")

        # 5. Atomic same-volume publish.
        os.replace(staging_dir, final_dir)
    except Exception:
        # Clean ONLY our own staging folder using validated non-link traversal.
        if staging_dir.exists():
            with contextlib.suppress(MemoryBackupError, OSError):
                safe_rmtree_validated(backups_dir, staging_dir)
        raise

    # 6. Prune only AFTER new backup is fully verified and published.
    # Never let an incomplete backup push out an older one that may hold the damaged records.
    pruned: tuple[str, ...] = ()
    if skipped_ids:
        logger.warning(
            "Backup left out %d unreadable record(s); no old backups were pruned.",
            len(skipped_ids),
        )
    else:
        pruned = prune_backups(
            backups_dir,
            retain=retain,
            passphrase=passphrase,
            expected_model_id=vectors.model_id,
            expected_dim=vectors.dim,
        )
    logger.info(
        "Verified encrypted backup published (records=%d, pruned=%d).",
        s_p_count,
        len(pruned),
    )
    return BackupResult(
        backup_id=backup_id,
        backup_dir=final_dir,
        primary_record_count=s_p_count,
        vector_record_count=s_v_count,
        primary_generation_id=int(p_info["generation_id"]),
        vector_generation_id=int(v_info["generation_id"]),
        pruned_backup_ids=pruned,
        skipped_unreadable_ids=tuple(skipped_ids),
    )


def restore_backup(
    base_dir: Path,
    backup_dir: Path,
    passphrase: str,
    *,
    confirmation: str,
    key_manager: KeyManager,
    db: MemoryDatabase,
    vectors: VectorIndex,
    protector: DPAPIProtector | None = None,
    crash_hook: CrashHook | None = None,
) -> RestoreResult:
    """Verify completely, stage on same volume, and atomically restore over live memory DBs."""
    if not isinstance(confirmation, str) or confirmation != RESTORE_CONFIRMATION_PHRASE:
        raise MemoryConsentError(
            f"Destructive restore requires exact confirmation phrase: "
            f"'{RESTORE_CONFIRMATION_PHRASE}'."
        )

    # Validate base_dir and backup_dir against symlinks, junctions, and reparse points.
    assert_no_reparse_point(base_dir)
    assert_no_reparse_point(backup_dir)

    # Full read-only verification BEFORE creating staging or touching live files.
    verification, snapshot_dek = _verify_backup_internal(
        backup_dir,
        passphrase,
        expected_model_id=vectors.model_id,
        expected_dim=vectors.dim,
    )

    base_dir.mkdir(parents=True, exist_ok=True)
    finish_committed_restore(base_dir)
    if set(detect_interrupted_restore(base_dir)) - {RESTORE_STAGING_DIRNAME}:
        raise MemoryBackupError(
            "An earlier restore was interrupted; run 'sam memory restore-rollback' first."
        )

    staging_dir = base_dir / RESTORE_STAGING_DIRNAME
    ensure_safe_child_path(base_dir, staging_dir, label="restore staging")
    if staging_dir.exists():
        safe_rmtree_validated(base_dir, staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        active_protector = protector or key_manager._get_protector()
        wrapped = active_protector.protect(snapshot_dek)
        kv = verification.snapshot_key_version
        new_env_payload = {
            "format_version": ENVELOPE_FORMAT_VERSION,
            "active_key_version": kv,
            "deks": {str(kv): base64.b64encode(wrapped).decode("ascii")},
            "created_at": datetime.now(tz=UTC).isoformat(),
        }
        for name in (BACKUP_PRIMARY_FILENAME, BACKUP_VECTOR_FILENAME):
            shutil.copy2(backup_dir / name, staging_dir / name)
            _fsync_file(staging_dir / name)
        atomic_write_json(staging_dir / "key.envelope", new_env_payload)
        restrict_envelope_permissions(staging_dir / "key.envelope")
        if crash_hook is not None:
            crash_hook("RESTORE_STAGED")
    except Exception:
        # Live files are untouched, so leftover staging must not block the next open.
        with contextlib.suppress(MemoryBackupError, OSError):
            safe_rmtree_validated(base_dir, staging_dir)
        raise

    was_open = db.is_open
    vectors.close()
    db.close()
    journal_path = base_dir / RESTORE_JOURNAL_FILENAME

    try:
        absent = [name for name in _RESTORE_LIVE_FILES if not (base_dir / name).exists()]
        atomic_write_json(journal_path, {"phase": "started", "absent": absent})
        for name in _RESTORE_LIVE_FILES:
            live = base_dir / name
            prev = base_dir / f"{PREV_RESTORE_PREFIX}{name}"
            live_wal, live_shm = _sidecar_paths(live)
            # The WAL can hold committed rows after a crash, so it moves aside too, and first:
            # a WAL without its aside DB still belongs to the untouched live DB.
            if live_wal.exists():
                os.replace(live_wal, _sidecar_paths(prev)[0])
            live_shm.unlink(missing_ok=True)
            if live.exists():
                os.replace(live, prev)

        for name in _RESTORE_LIVE_FILES:
            os.replace(staging_dir / name, base_dir / name)

        if crash_hook is not None:
            crash_hook("RESTORE_SWAPPED")

        # Reopen & verify restored live state, including decryption of every record.
        key_manager.unlock()
        db.open()
        vectors.open()
        p_chk = db.integrity_check()
        v_chk = vectors.integrity_check()
        if not p_chk["ok"] or not v_chk["ok"]:
            raise MemoryBackupError("Restored live database failed integrity check.")
        pairs = db.list_id_hmac_pairs()
        if pairs != vectors.list_id_hmac_pairs():
            raise MemoryBackupError("Restored primary/vector HMAC correspondence mismatch.")
        for memory_id, payload_hmac in pairs.items():
            db.get(memory_id)
            vectors.get(memory_id, expected_payload_hmac=payload_hmac)
        # From here an interruption finishes the restore instead of undoing it.
        atomic_write_json(journal_path, {"phase": "committed"})
    except Exception as exc:
        vectors.close()
        db.close()
        try:
            _put_back_previous_files(base_dir)
        except (OSError, MemoryBackupError):
            raise MemoryBackupError(
                "Restore failed AND rollback hit a file lock; recovery files preserved. "
                "Close other SAM processes, then run 'sam memory restore-rollback'."
            ) from exc
        with contextlib.suppress(MemoryBackupError, OSError):
            _clear_rolled_back_artifacts(base_dir)
        key_manager.lock()
        if was_open:
            # Best effort: the previous store may itself be the damaged one being replaced.
            with contextlib.suppress(MemoryKeyError, MemoryDatabaseError, MemoryValidationError):
                key_manager.unlock()
                db.open()
                vectors.open()
        if isinstance(exc, MemoryBackupError):
            raise
        raise MemoryBackupError("Restore failed and rolled back to previous live DBs.") from exc

    if crash_hook is not None:
        crash_hook("RESTORE_COMMITTED")
    finish_committed_restore(base_dir)

    logger.info(
        "Encrypted backup restored cleanly (primary=%d, vector=%d, kv=%d).",
        verification.primary_record_count,
        verification.vector_record_count,
        verification.snapshot_key_version,
    )
    return RestoreResult(
        backup_id=verification.backup_id,
        restored_primary_count=verification.primary_record_count,
        restored_vector_count=verification.vector_record_count,
        active_key_version=verification.snapshot_key_version,
    )
