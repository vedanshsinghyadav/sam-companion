"""Crash-safe coordinated DEK rotation and reality-first recovery (SAM V3 M6 Stage D).

Design invariants:
- `rotation_journal.json` is strictly ADVISORY metadata. Actual `key.envelope`
  contents, `MemoryDatabase.distinct_key_versions()`, `VectorIndex.distinct_key_versions()`,
  and authenticated payload checks are ALWAYS authoritative.
- Retiring DEKs are NEVER dropped until BOTH databases are independently
  verified (integrity, key version, AEAD/HMAC decrypt, and active ID/HMAC match)
  under the new key version and `promote_key_version()` has persisted durably.
- Vector database rotation uses a same-volume staged SQLite file
  (`vector_index.rotating.sqlite`) and Windows-safe multi-file replacement that
  preserves `vector_index.prev.sqlite` until the swapped DB passes verification.
- Mixed key versions, missing DEKs, ambiguous states, or corrupt data ALWAYS
  fail closed without destroying keys or recovery artifacts.
- Zero plaintext, DEKs, tokens, or memory IDs appear in journals, logs, or errors.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sam.core.config import atomic_write_json
from sam.memory.crypto import KeyManager, restrict_envelope_permissions
from sam.memory.database import MemoryDatabase
from sam.memory.errors import (
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryRotationError,
    MemoryValidationError,
)
from sam.memory.vector_index import VectorIndex

logger = logging.getLogger("sam.memory.rotation")

JOURNAL_FILENAME = "rotation_journal.json"
JOURNAL_FORMAT_VERSION = 1
ROTATING_VECTOR_SUFFIX = ".rotating.sqlite"
PREV_VECTOR_SUFFIX = ".prev.sqlite"

STAGE_KEY_STAGED = "KEY_STAGED"
STAGE_PRIMARY_ROTATED = "PRIMARY_ROTATED"
STAGE_VECTOR_STAGED = "VECTOR_STAGED"
STAGE_VECTOR_SWAPPED = "VECTOR_SWAPPED"
STAGE_PROMOTED = "PROMOTED"

CrashHook = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class RotationResult:
    """Result of a completed coordinated key rotation."""

    from_key_version: int
    to_key_version: int
    primary_reencrypted: int
    vector_reencrypted: int
    primary_generation_id: int
    vector_generation_id: int
    dropped_key_versions: tuple[int, ...]
    recovered: bool = False


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    """Result of reality-first startup rotation recovery."""

    action: str  # "clean" | "resumed_forward"
    active_key_version: int
    dropped_key_versions: tuple[int, ...]
    stale_journal_removed: bool
    artifacts_cleaned: int


def _rotating_vector_path(vector_db_path: Path) -> Path:
    return vector_db_path.with_name(vector_db_path.stem + ROTATING_VECTOR_SUFFIX)


def _prev_vector_path(vector_db_path: Path) -> Path:
    return vector_db_path.with_name(vector_db_path.stem + PREV_VECTOR_SUFFIX)


def _journal_path(base_dir: Path) -> Path:
    return base_dir / JOURNAL_FILENAME


def _sidecar_paths(db_path: Path) -> tuple[Path, Path]:
    return (
        db_path.with_name(db_path.name + "-wal"),
        db_path.with_name(db_path.name + "-shm"),
    )


def _write_journal(
    path: Path,
    *,
    stage: str,
    from_kv: int,
    to_kv: int,
    primary_gen: int,
    vector_gen: int,
) -> None:
    payload = {
        "format_version": JOURNAL_FORMAT_VERSION,
        "stage": stage,
        "from_key_version": from_kv,
        "to_key_version": to_kv,
        "primary_generation_id": primary_gen,
        "vector_generation_id": vector_gen,
        "updated_at": datetime.now(tz=UTC).isoformat(),
    }
    try:
        atomic_write_json(path, payload)
    except OSError as exc:
        raise MemoryRotationError("Failed to write rotation journal atomically.") from exc
    restrict_envelope_permissions(path)


def _read_journal_advisory(path: Path) -> dict[str, Any] | None:
    """Read advisory journal without trusting it over actual database state."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        logger.warning("Advisory rotation journal unreadable; relying on actual DB state.")
    return None


def _fsync_file(path: Path) -> None:
    # Windows CRT requires a writable handle ("r+b") for os.fsync / FlushFileBuffers.
    with path.open("r+b") as fh:
        os.fsync(fh.fileno())


def _remove_file_if_exists(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _cleanup_temp_artifacts(vector_db_path: Path) -> int:
    cleaned = 0
    for candidate in (
        _rotating_vector_path(vector_db_path),
        _prev_vector_path(vector_db_path),
        *_sidecar_paths(_rotating_vector_path(vector_db_path)),
        *_sidecar_paths(_prev_vector_path(vector_db_path)),
    ):
        if _remove_file_if_exists(candidate):
            cleaned += 1
    return cleaned


def _verify_pair(
    db: MemoryDatabase,
    vectors: VectorIndex,
    *,
    expected_kv: int,
) -> tuple[int, int]:
    """Independently verify integrity, key versions, decryption, and ID/HMAC correspondence."""
    p_chk = db.integrity_check()
    v_chk = vectors.integrity_check()
    if not p_chk["ok"]:
        raise MemoryRotationError("Primary database structural integrity check failed.")
    if not v_chk["ok"]:
        raise MemoryRotationError("Vector index structural integrity check failed.")

    p_versions = db.distinct_key_versions()
    v_versions = vectors.distinct_key_versions()
    if p_versions and p_versions != {expected_kv}:
        raise MemoryRotationError(
            f"Primary database key versions {sorted(p_versions)} do not match target {expected_kv}."
        )
    if v_versions and v_versions != {expected_kv}:
        raise MemoryRotationError(
            f"Vector index key versions {sorted(v_versions)} do not match target {expected_kv}."
        )

    # Full decrypt + HMAC verification of active primary records.
    primary_pairs = db.list_id_hmac_pairs()
    for mid in primary_pairs:
        rec = db.get(mid)
        if rec.key_version != expected_kv:
            raise MemoryRotationError("Primary record key version mismatch during verification.")

    # Full decrypt + HMAC verification of every vector entry matching active primary records.
    vector_pairs = vectors.list_id_hmac_pairs()
    for mid, v_hmac in vector_pairs.items():
        expected_p_hmac = primary_pairs.get(mid)
        if expected_p_hmac is not None and v_hmac != expected_p_hmac:
            raise MemoryRotationError(
                "Vector payload_hmac does not match rotated primary database."
            )
        vectors.get(mid, expected_payload_hmac=expected_p_hmac)

    return int(p_chk["generation_id"]), int(v_chk["generation_id"])


def _build_staged_vector_db(
    vectors: VectorIndex,
    key_manager: KeyManager,
    *,
    target_kv: int,
    payload_hmac_overrides: dict[str, bytes],
) -> tuple[Path, int, int]:
    """Snapshot live vector DB to same-volume staged file, re-encrypt, verify, and fsync."""
    live_path = vectors.db_path
    staged_path = _rotating_vector_path(live_path)

    # Clean any stale staged artifact before creating a fresh snapshot.
    for stale in (staged_path, *_sidecar_paths(staged_path)):
        _remove_file_if_exists(stale)

    try:
        vectors.checkpoint()
    except sqlite3.Error as exc:
        raise MemoryRotationError("Failed to checkpoint live vector DB before staging.") from exc

    src_conn = sqlite3.connect(str(live_path), timeout=5.0)
    dst_conn = sqlite3.connect(str(staged_path), timeout=5.0)
    try:
        src_conn.backup(dst_conn)
    except sqlite3.Error as exc:
        raise MemoryRotationError("Failed to snapshot vector DB to staged file.") from exc
    finally:
        dst_conn.close()
        src_conn.close()

    staged = VectorIndex(
        staged_path,
        key_manager,
        provider_id=vectors.provider_id,
        model_id=vectors.model_id,
        dim=vectors.dim,
    )
    try:
        staged.open()
        res = staged.reencrypt_all(target_kv, payload_hmac_overrides=payload_hmac_overrides)
        if not res["checkpoint_ok"]:
            raise MemoryRotationError("Staged vector DB WAL checkpoint reported busy.")
        chk = staged.integrity_check()
        if not chk["ok"]:
            raise MemoryRotationError("Staged vector DB failed integrity check.")
        v_versions = staged.distinct_key_versions()
        if v_versions and v_versions != {target_kv}:
            raise MemoryRotationError("Staged vector DB contains unexpected key versions.")
        for mid in staged.list_id_hmac_pairs():
            staged.get(mid, expected_payload_hmac=payload_hmac_overrides.get(mid))
        reencrypted_count = int(res["reencrypted_count"])
        vector_gen = int(res["generation_id"])
    finally:
        staged.close()

    # Remove staged sidecars after clean close/checkpoint and fsync the main file.
    for sidecar in _sidecar_paths(staged_path):
        _remove_file_if_exists(sidecar)
    _fsync_file(staged_path)
    return staged_path, reencrypted_count, vector_gen


def _swap_vector_db_windows(
    vectors: VectorIndex,
    *,
    staged_path: Path,
    target_kv: int,
    primary_pairs: dict[str, bytes],
) -> None:
    """Multi-file Windows-safe swap preserving `.prev.sqlite` until reopened & verified."""
    live_path = vectors.db_path
    prev_path = _prev_vector_path(live_path)

    if not staged_path.exists():
        raise MemoryRotationError("Staged vector database is missing before swap.")

    # Do not overwrite an unverified previous backup file.
    if prev_path.exists():
        raise MemoryRotationError(
            "Existing vector_index.prev.sqlite detected; refusing to overwrite recovery file."
        )

    try:
        vectors.checkpoint()
    except sqlite3.Error as exc:
        raise MemoryRotationError("Failed to checkpoint live vector DB before swap.") from exc
    vectors.close()

    try:
        os.replace(live_path, prev_path)
    except OSError as exc:
        # Live DB is still at original path; attempt to reopen it safely.
        vectors.open()
        raise MemoryRotationError(
            "Windows file lock prevented moving live vector DB aside; recovery files preserved."
        ) from exc

    # Remove orphaned live WAL/SHM only after live DB moved aside.
    for sidecar in _sidecar_paths(live_path):
        _remove_file_if_exists(sidecar)

    try:
        os.replace(staged_path, live_path)
        vectors.open()
        chk = vectors.integrity_check()
        if not chk["ok"]:
            raise MemoryRotationError("Swapped vector DB failed integrity check.")
        v_versions = vectors.distinct_key_versions()
        if v_versions and v_versions != {target_kv}:
            raise MemoryRotationError("Swapped vector DB contains unexpected key versions.")
        for mid, v_hmac in vectors.list_id_hmac_pairs().items():
            expected = primary_pairs.get(mid)
            if expected is not None and v_hmac != expected:
                raise MemoryRotationError("Swapped vector DB payload_hmac mismatch.")
            vectors.get(mid, expected_payload_hmac=expected)
    except Exception as exc:
        vectors.close()
        for sidecar in _sidecar_paths(live_path):
            _remove_file_if_exists(sidecar)
        try:
            if live_path.exists() and not staged_path.exists():
                os.replace(live_path, staged_path)
            if prev_path.exists():
                os.replace(prev_path, live_path)
            vectors.open()
        except OSError:
            raise MemoryRotationError(
                "Vector DB swap failed AND rollback encountered a file lock; "
                "recovery files preserved."
            ) from exc
        if isinstance(exc, MemoryRotationError):
            raise
        raise MemoryRotationError("Vector DB swap failed and rolled back to previous DB.") from exc

    # Swap verified cleanly: now safe to remove .prev.sqlite and sidecars.
    for candidate in (prev_path, *_sidecar_paths(prev_path)):
        _remove_file_if_exists(candidate)


def _complete_rotation_from_state(
    base_dir: Path,
    key_manager: KeyManager,
    db: MemoryDatabase,
    vectors: VectorIndex,
    *,
    from_kv: int,
    to_kv: int,
    need_primary: bool,
    need_vector: bool,
    crash_hook: CrashHook | None = None,
    recovered: bool = False,
) -> RotationResult:
    j_path = _journal_path(base_dir)
    primary_count = 0
    vector_count = 0
    p_gen = db.generation_id
    v_gen = vectors.generation_id

    if need_primary:
        p_res = db.reencrypt_all(to_kv)
        if not p_res["checkpoint_ok"]:
            raise MemoryRotationError("Primary DB WAL checkpoint reported busy during rotation.")
        primary_count = int(p_res["reencrypted_count"])
        p_gen = int(p_res["generation_id"])
        _write_journal(
            j_path,
            stage=STAGE_PRIMARY_ROTATED,
            from_kv=from_kv,
            to_kv=to_kv,
            primary_gen=p_gen,
            vector_gen=v_gen,
        )
        if crash_hook is not None:
            crash_hook(STAGE_PRIMARY_ROTATED)

    primary_pairs = db.list_id_hmac_pairs()

    if need_vector:
        staged_path, vector_count, v_gen = _build_staged_vector_db(
            vectors,
            key_manager,
            target_kv=to_kv,
            payload_hmac_overrides=primary_pairs,
        )
        _write_journal(
            j_path,
            stage=STAGE_VECTOR_STAGED,
            from_kv=from_kv,
            to_kv=to_kv,
            primary_gen=p_gen,
            vector_gen=v_gen,
        )
        if crash_hook is not None:
            crash_hook(STAGE_VECTOR_STAGED)

        _swap_vector_db_windows(
            vectors,
            staged_path=staged_path,
            target_kv=to_kv,
            primary_pairs=primary_pairs,
        )
        _write_journal(
            j_path,
            stage=STAGE_VECTOR_SWAPPED,
            from_kv=from_kv,
            to_kv=to_kv,
            primary_gen=p_gen,
            vector_gen=vectors.generation_id,
        )
        if crash_hook is not None:
            crash_hook(STAGE_VECTOR_SWAPPED)

    # Stage 5: Independent full verification BEFORE promoting active key version.
    p_gen, v_gen = _verify_pair(db, vectors, expected_kv=to_kv)
    key_manager.promote_key_version(to_kv)
    _write_journal(
        j_path,
        stage=STAGE_PROMOTED,
        from_kv=from_kv,
        to_kv=to_kv,
        primary_gen=p_gen,
        vector_gen=v_gen,
    )
    if crash_hook is not None:
        crash_hook(STAGE_PROMOTED)

    # Stage 6: Drop retiring DEKs only AFTER durable promotion & full verification.
    dropped = key_manager.finalize_key_version(to_kv)
    _remove_file_if_exists(j_path)
    _cleanup_temp_artifacts(vectors.db_path)

    logger.info(
        "Coordinated DEK rotation complete (from_kv=%d, to_kv=%d, primary=%d, vector=%d, "
        "recovered=%s).",
        from_kv,
        to_kv,
        primary_count,
        vector_count,
        recovered,
    )
    return RotationResult(
        from_key_version=from_kv,
        to_key_version=to_kv,
        primary_reencrypted=primary_count,
        vector_reencrypted=vector_count,
        primary_generation_id=p_gen,
        vector_generation_id=v_gen,
        dropped_key_versions=dropped,
        recovered=recovered,
    )


def rotate_keys(
    base_dir: Path,
    key_manager: KeyManager,
    db: MemoryDatabase,
    vectors: VectorIndex,
    *,
    crash_hook: CrashHook | None = None,
) -> RotationResult:
    """Execute crash-safe 6-stage coordinated DEK rotation across both databases."""
    if not key_manager.is_unlocked:
        raise MemoryKeyError("KeyManager must be unlocked before rotating keys.")

    if len(key_manager.available_key_versions) != 1:
        raise MemoryRotationError(
            "Multiple key versions already present in envelope; run recover_rotation() first."
        )

    from_kv = key_manager.active_key_version
    p_versions = db.distinct_key_versions()
    v_versions = vectors.distinct_key_versions()

    if p_versions and p_versions != {from_kv}:
        raise MemoryRotationError(
            f"Primary DB versions {sorted(p_versions)} do not match active key {from_kv}."
        )
    if v_versions and v_versions != {from_kv}:
        raise MemoryRotationError(
            f"Vector DB versions {sorted(v_versions)} do not match active key {from_kv}."
        )

    # Pre-flight verification before staging next DEK.
    _verify_pair(db, vectors, expected_kv=from_kv)

    # Stage 1: Stage and persist new DEK without promoting it.
    to_kv = key_manager.stage_next_dek()
    _write_journal(
        _journal_path(base_dir),
        stage=STAGE_KEY_STAGED,
        from_kv=from_kv,
        to_kv=to_kv,
        primary_gen=db.generation_id,
        vector_gen=vectors.generation_id,
    )
    if crash_hook is not None:
        crash_hook(STAGE_KEY_STAGED)

    return _complete_rotation_from_state(
        base_dir,
        key_manager,
        db,
        vectors,
        from_kv=from_kv,
        to_kv=to_kv,
        need_primary=True,
        need_vector=True,
        crash_hook=crash_hook,
        recovered=False,
    )


def recover_rotation(
    base_dir: Path,
    key_manager: KeyManager,
    db: MemoryDatabase,
    vectors: VectorIndex,
) -> RecoveryResult:
    """Reality-first, idempotent recovery from interrupted DEK rotations.

    Inspects actual envelope DEKs and both databases' key versions FIRST.
    `rotation_journal.json` is strictly advisory.
    """
    if not key_manager.is_unlocked:
        raise MemoryKeyError("KeyManager must be unlocked before rotation recovery.")

    j_path = _journal_path(base_dir)
    _ = _read_journal_advisory(j_path)  # Advisory only; never overrides DB reality.

    env_versions = key_manager.available_key_versions
    if len(env_versions) > 2:
        raise MemoryRotationError(
            f"Ambiguous key envelope with {len(env_versions)} versions; failing closed."
        )

    p_versions = db.distinct_key_versions()
    v_versions = vectors.distinct_key_versions()

    if len(p_versions) > 1:
        raise MemoryRotationError(
            f"Primary DB has mixed key versions {sorted(p_versions)}; failing closed."
        )
    if len(v_versions) > 1:
        raise MemoryRotationError(
            f"Vector DB has mixed key versions {sorted(v_versions)}; failing closed."
        )

    env_set = set(env_versions)
    missing_from_env = (p_versions | v_versions) - env_set
    if missing_from_env:
        raise MemoryKeyError(
            f"Required key version(s) {sorted(missing_from_env)} missing from envelope."
        )

    # Case 1: Clean single-key envelope.
    if len(env_versions) == 1:
        active_kv = env_versions[0]
        try:
            _verify_pair(db, vectors, expected_kv=active_kv)
        except (MemoryDecryptionError, MemoryIntegrityError, MemoryValidationError) as exc:
            raise MemoryRotationError("Database integrity verification failed.") from exc
        stale_removed = _remove_file_if_exists(j_path)
        cleaned = _cleanup_temp_artifacts(vectors.db_path)
        return RecoveryResult(
            action="clean",
            active_key_version=active_kv,
            dropped_key_versions=(),
            stale_journal_removed=stale_removed,
            artifacts_cleaned=cleaned,
        )

    # Case 2: Dual-key envelope {low_kv, high_kv} -> infer authoritative transition state.
    low_kv, high_kv = env_versions
    p_kv = next(iter(p_versions)) if p_versions else None
    v_kv = next(iter(v_versions)) if v_versions else None

    if p_kv is None and v_kv is None:
        need_primary = False
        need_vector = False
    elif p_kv == low_kv and v_kv in (low_kv, None):
        need_primary = True
        need_vector = True
    elif p_kv == high_kv and v_kv == low_kv:
        need_primary = False
        need_vector = True
    elif p_kv == high_kv and v_kv in (high_kv, None):
        need_primary = False
        need_vector = False
    elif p_kv is None and v_kv == low_kv:
        need_primary = False
        need_vector = True
    elif p_kv is None and v_kv == high_kv:
        need_primary = False
        need_vector = False
    else:
        # e.g., primary still on low_kv while vector already moved ahead to high_kv.
        raise MemoryRotationError(
            "Ambiguous cross-database key-version state detected; failing closed "
            "without discarding either key."
        )

    # Never blindly overwrite an unverified previous vector DB file during recovery.
    prev_path = _prev_vector_path(vectors.db_path)
    if prev_path.exists() and need_vector:
        raise MemoryRotationError(
            "Unverified vector_index.prev.sqlite present; manual inspection required "
            "before rebuilding vector DB."
        )

    res = _complete_rotation_from_state(
        base_dir,
        key_manager,
        db,
        vectors,
        from_kv=low_kv,
        to_kv=high_kv,
        need_primary=need_primary,
        need_vector=need_vector,
        recovered=True,
    )
    return RecoveryResult(
        action="resumed_forward",
        active_key_version=res.to_key_version,
        dropped_key_versions=res.dropped_key_versions,
        stale_journal_removed=True,
        artifacts_cleaned=0,
    )
