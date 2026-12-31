"""MemoryManager coordinating SAM V3 primary SQLite store and vector index (M5).

Lock ordering (STRICT — never reverse):
    1. In-process `self._lock` (`threading.RLock`)
    2. Cross-process `AdvisoryFileLock` (`<base_dir>/.write.lock`, `msvcrt.locking`)
    3. Authoritative `MemoryDatabase._lock`
    4. Rebuildable `VectorIndex._lock`

Design invariants:
- `incognito=True` guarantees ZERO persistent writes and ZERO filesystem
  initialization (no directories, lock files, envelopes, or databases created).
- `allow_short_term_persistence=False` by default (fail closed).
  - `long_term` always requires `user_approved=True`.
  - `short_term` requires `allow_short_term_persistence=True` or `user_approved=True`.
- `MemoryDatabase` is always authoritative. Vector candidates are validated
  against current active `(memory_id, payload_hmac)` pairs before being returned.
- Partial indexing failures on `create()` / `update()` never claim success: they
  return explicit `index_status="degraded"` with recovery instructions.
- Two-phase deletion (`pending_delete` -> vector delete -> primary hard delete)
  returns `status="deleted"` ONLY when both storage layers confirm absence.
- Zero plaintext memory content, vectors, or keys in logs, errors, or audit rows.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from sam.core.config import atomic_write_json
from sam.memory.backup import (
    DEFAULT_BACKUP_RETENTION,
    BackupResult,
    BackupVerification,
    RestoreResult,
    assert_no_interrupted_restore,
    detect_interrupted_restore,
    finish_committed_restore,
)
from sam.memory.backup import create_backup as _create_backup
from sam.memory.backup import restore_backup as _restore_backup
from sam.memory.backup import rollback_interrupted_restore as _rollback_interrupted_restore
from sam.memory.backup import verify_backup as _verify_backup
from sam.memory.crypto import (
    KeyManager,
    restrict_directory_permissions,
    restrict_envelope_permissions,
)
from sam.memory.database import UNREADABLE_RECORD_ERRORS
from sam.memory.embeddings import EmbeddingProvider, HashedNgramEmbedder
from sam.memory.errors import (
    MemoryBackupError,
    MemoryBusyError,
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryEncryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryRotationError,
    MemoryValidationError,
    MemoryWipeError,
)
from sam.memory.errors import MemoryError as SamMemoryError
from sam.memory.fs_safety import assert_no_reparse_point
from sam.memory.models import MemoryPayload, MemoryRecord, utc_now_iso
from sam.memory.rotation import (
    JOURNAL_FILENAME,
    RecoveryResult,
    RotationResult,
    _prev_vector_path,
    _rotating_vector_path,
)
from sam.memory.rotation import recover_rotation as _recover_rotation
from sam.memory.rotation import rotate_keys as _rotate_keys
from sam.memory.vector_index import VectorIndex
from sam.memory.wipe import WipeResult, assert_no_interrupted_wipe, detect_interrupted_wipe
from sam.memory.wipe import wipe_memory as _wipe_memory

if sys.platform == "win32":
    import msvcrt
else:  # pragma: no cover - Windows is the primary target platform
    import fcntl

logger = logging.getLogger("sam.memory.manager")

KEY_ENVELOPE_FILENAME = "key.envelope"
PRIMARY_DB_FILENAME = "memory.sqlite"
VECTOR_DB_FILENAME = "vector_index.sqlite"
LOCK_FILENAME = ".write.lock"
DEFAULT_LOCK_TIMEOUT_S = 5.0
SHORT_TERM_DEFAULT_TTL = timedelta(hours=24)
_LOCK_RETRY_INTERVAL_S = 0.02
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)

IndexStatus = Literal["indexed", "degraded"]
DeleteStatus = Literal["deleted", "partial", "not_found"]
SearchSource = Literal["hybrid", "vector", "lexical_fallback"]


@dataclass(frozen=True, slots=True)
class CreateResult:
    """Result of `MemoryManager.create()` with explicit indexing status."""

    record: MemoryRecord
    index_status: IndexStatus
    recovery_hint: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateResult:
    """Result of `MemoryManager.update()` with explicit indexing status."""

    record: MemoryRecord
    index_status: IndexStatus
    recovery_hint: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteResult:
    """Result of two-phase `MemoryManager.delete()` verified across both layers."""

    memory_id: str
    status: DeleteStatus
    vector_deleted: bool
    primary_deleted: bool


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Authoritative search result combining lexical and/or vector similarity."""

    record: MemoryRecord
    score: float
    lexical_score: float
    vector_score: float
    source: SearchSource


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    """Summary of reconciliation and recovery actions executed across both stores."""

    pending_deletes_finished: int
    pending_deletes_failed: int
    expired_purged: int
    orphans_removed: int
    stale_reindexed: int
    missing_reindexed: int
    corrupt_vectors_reindexed: int
    index_rebuilt: bool
    unreadable_records: int = 0


class AdvisoryFileLock:
    """Cross-process advisory file lock with bounded timeout (contains zero secrets)."""

    def __init__(self, lock_path: Path, *, timeout_s: float = DEFAULT_LOCK_TIMEOUT_S) -> None:
        if timeout_s <= 0:
            raise MemoryValidationError("lock timeout_s must be positive.")
        self.lock_path = lock_path
        self.timeout_s = float(timeout_s)
        self._fd: int | None = None

    def acquire(self) -> None:
        """Acquire exclusive lock within `timeout_s` or raise `MemoryBusyError`."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout_s
        existed_before = self.lock_path.exists()

        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR)
        if not existed_before:
            restrict_envelope_permissions(self.lock_path)
        try:
            # Ensure at least 1 byte exists for msvcrt byte-range locking (no secrets).
            if os.fstat(fd).st_size == 0:
                with suppress(OSError):  # Another one was faster and holds the lock already.
                    os.write(fd, b"\x00")
            while True:
                try:
                    if sys.platform == "win32":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:  # pragma: no cover
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._fd = fd
                    return
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise MemoryBusyError(
                            f"Could not acquire memory lock within {self.timeout_s:.2f}s."
                        ) from exc
                    time.sleep(_LOCK_RETRY_INTERVAL_S)
        except Exception:
            os.close(fd)
            raise

    def release(self) -> None:
        """Release the advisory lock and close the descriptor safely."""
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(fd)

    def __enter__(self) -> AdvisoryFileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()


def _default_expiry() -> str:
    return (datetime.now(tz=UTC) + SHORT_TERM_DEFAULT_TTL).isoformat()


def _tokenize(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold().strip()
    return set(_TOKEN_RE.findall(normalized))


def _lexical_overlap_score(query: str, query_tokens: set[str], record: MemoryRecord) -> float:
    """Compute bounded [0.0, 1.0] in-memory lexical overlap score for a record."""
    if not query_tokens:
        return 0.0
    combined = " ".join(
        part
        for part in (
            record.payload.text,
            record.payload.summary,
            record.payload.category,
            " ".join(record.payload.tags),
        )
        if part
    )
    doc_norm = unicodedata.normalize("NFKC", combined).casefold()
    doc_tokens = set(_TOKEN_RE.findall(doc_norm))
    if not doc_tokens:
        return 0.0
    overlap = len(query_tokens & doc_tokens) / len(query_tokens)
    q_norm = unicodedata.normalize("NFKC", query).casefold().strip()
    phrase_bonus = 0.2 if q_norm and q_norm in doc_norm else 0.0
    return min(1.0, overlap + phrase_bonus)


def _embed_text_for_payload(payload: MemoryPayload) -> str:
    """Compose text passed to the local embedding provider (in memory only)."""
    parts = [payload.text]
    if payload.summary:
        parts.append(payload.summary)
    if payload.tags:
        parts.append(" ".join(payload.tags))
    return " ".join(parts)


class MemoryManager:
    """Coordinates encrypted SQLite memory store and local encrypted vector index."""

    def __init__(
        self,
        base_dir: Path,
        *,
        key_manager: KeyManager | None = None,
        embedder: EmbeddingProvider | None = None,
        incognito: bool = False,
        allow_init: bool = False,
        allow_short_term_persistence: bool = False,
        lock_timeout_s: float = DEFAULT_LOCK_TIMEOUT_S,
        vector_dim: int = 256,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.incognito = bool(incognito)
        self.allow_init = bool(allow_init)
        self.allow_short_term_persistence = bool(allow_short_term_persistence)
        self.lock_timeout_s = float(lock_timeout_s)

        self.envelope_path = self.base_dir / KEY_ENVELOPE_FILENAME
        self.primary_db_path = self.base_dir / PRIMARY_DB_FILENAME
        self.vector_db_path = self.base_dir / VECTOR_DB_FILENAME
        self.lock_path = self.base_dir / LOCK_FILENAME

        self._embedder: EmbeddingProvider = embedder or HashedNgramEmbedder(dim=vector_dim)
        self._key_manager: KeyManager = key_manager or KeyManager(
            self.envelope_path,
            existing_db_paths=(self.primary_db_path, self.vector_db_path),
        )
        # Lazy imports keep MemoryManager lightweight when unused.
        from sam.memory.database import MemoryDatabase

        self._db = MemoryDatabase(self.primary_db_path, self._key_manager)
        self._vectors = VectorIndex(
            self.vector_db_path,
            self._key_manager,
            provider_id=self._embedder.provider_id,
            model_id=self._embedder.model_id,
            dim=self._embedder.dim,
        )
        self._lock = threading.RLock()
        self._file_lock = AdvisoryFileLock(self.lock_path, timeout_s=self.lock_timeout_s)
        self._file_lock_depth = 0
        self._is_open = False
        self._session_ids: set[str] = set()
        # IDs that the last list, search, or export had to leave out.
        self.last_unreadable_ids: tuple[str, ...] = ()

    @property
    def is_open(self) -> bool:
        return self._is_open

    def _reject_incognito(self, operation: str) -> None:
        if self.incognito:
            raise MemoryConsentError(
                f"Persistent memory operation '{operation}' is blocked in incognito mode."
            )

    @contextmanager
    def _locked_operation(self):
        """Enforce strict lock order: RLock -> cross-process AdvisoryFileLock."""
        with self._lock:
            if self._file_lock_depth == 0:
                self._file_lock.acquire()
            self._file_lock_depth += 1
            try:
                yield
            finally:
                self._file_lock_depth -= 1
                if self._file_lock_depth == 0:
                    self._file_lock.release()

    def _ensure_open(self, operation: str) -> None:
        self._reject_incognito(operation)
        if self._is_open and not self._key_manager.matches_envelope_on_disk():
            # Another process rotated or replaced the store. Writing with the old key would
            # leave rows that no surviving key can decrypt, so reopen with the current keys.
            logger.warning("Memory keys changed on disk; reopening the store.")
            self._close_stores()
        if not self._is_open:
            self.open()

    def _purge_expired(self) -> list[str]:
        """Delete expired short-term memories and their vectors; return their IDs."""
        expired_ids = self._db.purge_expired()
        for mid in expired_ids:
            self._safe_delete_vector(mid)
        return expired_ids

    def _ensure_open_for_access(self, operation: str) -> None:
        """Open the store and drop expired memories, so no operation can return one."""
        self._ensure_open(operation)
        self._purge_expired()

    def _note_unreadable(self, unreadable_ids: list[str]) -> None:
        self.last_unreadable_ids = tuple(unreadable_ids)
        if unreadable_ids:
            logger.warning("Skipped %d unreadable memory record(s).", len(unreadable_ids))

    def _open_vector_index(self) -> None:
        """Open the vector index, replacing it if it is damaged or has another dimension.

        It only holds data derived from the primary DB, so nothing is lost.
        """
        try:
            self._vectors.open()
            return
        except (MemoryDatabaseError, MemoryValidationError, sqlite3.Error) as exc:
            logger.warning("Vector index unusable (%s); rebuilding it.", type(exc).__name__)
            path = self.vector_db_path
            try:
                # Main file first: if another process holds it, nothing has been removed.
                for part in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
                    part.unlink(missing_ok=True)
            except OSError:
                raise MemoryDatabaseError(
                    "The search index needs a rebuild but another process is using it; "
                    "close other SAM processes and try again."
                ) from exc
        self._vectors.open()

    def _fill_empty_index(self) -> None:
        """Rebuild an index that lost everything (new file, or a crash during rotation)."""
        if self._vectors.list_id_hmac_pairs() or not self._db.list_id_hmac_pairs():
            return
        records, unreadable = self._db.read_active()
        for record in records:
            self._index_record(record)
        self._note_unreadable(unreadable)
        logger.info("Vector index rebuilt (count=%d).", len(records))

    def _enforce_write_consent(self, *, tier: str, user_approved: bool) -> None:
        if tier == "long_term" and not user_approved:
            raise MemoryConsentError("Long-term memory requires explicit user_approved=True.")
        if tier == "short_term" and not (self.allow_short_term_persistence or user_approved):
            raise MemoryConsentError(
                "Short-term persistence is disabled by default; set "
                "allow_short_term_persistence=True or pass user_approved=True."
            )

    def open(self) -> None:
        """Unlock keys and open both SQLite databases (blocked in incognito mode)."""
        self._reject_incognito("open")
        with self._locked_operation():
            if self._is_open:
                return
            # Fail closed BEFORE unlocking keys or opening DBs if wipe/restore was interrupted.
            assert_no_interrupted_wipe(self.base_dir)
            # A verified restore only needs its cleanup finished; an unverified one blocks.
            if not finish_committed_restore(self.base_dir):
                assert_no_interrupted_restore(self.base_dir)
            # Never reuse in-memory keys the envelope no longer holds.
            if self.envelope_path.exists():
                if not self._primary_db_has_data():
                    # SQLite would silently create an empty store here, hiding the loss.
                    raise MemoryDatabaseError(
                        "Memory database file is missing or empty although its key exists; "
                        "refusing to start an empty store. Put memory.sqlite back or restore a "
                        "backup. To start over, use 'sam memory wipe' and then 'init'."
                    )
                if not self._key_manager.matches_envelope_on_disk():
                    self._key_manager.unlock()
            elif self.allow_init:
                # initialize_new() refuses if any existing DB file is present.
                self._key_manager.initialize_new()
                restrict_directory_permissions(self.base_dir)
            else:
                raise MemoryKeyError(
                    "Key envelope is missing and allow_init=False; refusing to initialize."
                )

            self._db.open()
            try:
                self._open_vector_index()
                if self._needs_rotation_recovery():
                    _recover_rotation(
                        self.base_dir,
                        self._key_manager,
                        self._db,
                        self._vectors,
                    )
                self._fill_empty_index()
            except Exception:
                self._vectors.close()
                self._db.close()
                raise
            self._is_open = True

    def _primary_db_has_data(self) -> bool:
        """Return False if the primary DB is gone or empty (even a new one has a header)."""
        return self.primary_db_path.is_file() and self.primary_db_path.stat().st_size > 0

    def _needs_rotation_recovery(self) -> bool:
        if len(self._key_manager.available_key_versions) > 1:
            return True
        if (self.base_dir / JOURNAL_FILENAME).exists():
            return True
        if _rotating_vector_path(self.vector_db_path).exists():
            return True
        if _prev_vector_path(self.vector_db_path).exists():
            return True
        p_versions = self._db.distinct_key_versions()
        v_versions = self._vectors.distinct_key_versions()
        if len(p_versions) > 1 or len(v_versions) > 1:
            return True
        return bool(p_versions and v_versions and p_versions != v_versions)

    def rotate_keys(self) -> RotationResult:
        """Execute crash-safe coordinated DEK rotation across both databases."""
        self._reject_incognito("rotate_keys")
        with self._locked_operation():
            self._ensure_open("rotate_keys")
            _, unreadable = self._db.read_active()
            if unreadable:
                # Rotation deletes the old key, which would end any chance of recovery.
                raise MemoryRotationError(
                    f"Cannot rotate keys: {len(unreadable)} memory record(s) are unreadable "
                    f"({', '.join(unreadable[:5])}). Restore a backup or delete them first."
                )
            try:
                return _rotate_keys(
                    self.base_dir,
                    self._key_manager,
                    self._db,
                    self._vectors,
                )
            except Exception:
                # The store may be half rotated: the next operation must reopen and recover
                # before it writes. Closing also releases files another process may need.
                self._close_stores()
                raise

    def recover_rotation(self) -> RecoveryResult:
        """Run explicit reality-first rotation recovery across both databases."""
        self._reject_incognito("recover_rotation")
        with self._locked_operation():
            self._ensure_open("recover_rotation")
            return _recover_rotation(
                self.base_dir,
                self._key_manager,
                self._db,
                self._vectors,
            )

    def create_backup(
        self,
        backups_dir: Path,
        passphrase: str,
        *,
        retain: int = DEFAULT_BACKUP_RETENTION,
    ) -> BackupResult:
        """Reconcile and publish an independently encrypted, authenticated backup snapshot."""
        self._reject_incognito("create_backup")
        with self._locked_operation():
            self._ensure_open("create_backup")
            self.reconcile()
            return _create_backup(
                Path(backups_dir),
                self._db,
                self._vectors,
                self._embedder,
                passphrase,
                retain=retain,
            )

    def verify_backup(self, backup_dir: Path, passphrase: str) -> BackupVerification:
        """Verify an encrypted backup snapshot read-only without modifying live memory."""
        self._reject_incognito("verify_backup")
        return _verify_backup(
            Path(backup_dir),
            passphrase,
            expected_model_id=self._embedder.model_id,
            expected_dim=self._embedder.dim,
        )

    def restore_backup(
        self,
        backup_dir: Path,
        passphrase: str,
        *,
        confirmation: str,
    ) -> RestoreResult:
        """Verify and crash-safely restore an encrypted backup over live memory DBs."""
        self._reject_incognito("restore_backup")
        with self._locked_operation():
            # The live store is deliberately not opened first: restoring must work when it is
            # corrupt, wiped, or missing its key.
            assert_no_interrupted_wipe(self.base_dir)
            was_missing_key = not self.envelope_path.exists()
            try:
                res = _restore_backup(
                    self.base_dir,
                    Path(backup_dir),
                    passphrase,
                    confirmation=confirmation,
                    key_manager=self._key_manager,
                    db=self._db,
                    vectors=self._vectors,
                )
            except Exception:
                self._is_open = self._db.is_open and self._vectors.is_open
                if not self._is_open:
                    self._vectors.close()
                    self._db.close()
                raise
            self._is_open = True
            if was_missing_key:
                restrict_directory_permissions(self.base_dir)
            # Leftovers of an interrupted rotation belonged to the replaced store.
            if self._needs_rotation_recovery():
                _recover_rotation(self.base_dir, self._key_manager, self._db, self._vectors)
            return res

    def rollback_interrupted_restore(self, *, confirmation: str) -> list[str]:
        """Undo a restore interrupted midway (requires exact confirmation phrase)."""
        self._reject_incognito("rollback_interrupted_restore")
        with self._locked_operation():
            self._close_stores()
            return _rollback_interrupted_restore(
                self.base_dir,
                confirmation=confirmation,
                protector=self._key_manager._get_protector(),
            )

    def wipe(
        self,
        *,
        confirmation: str,
        include_backups: bool = False,
        backups_dir: Path | None = None,
    ) -> WipeResult:
        """Execute consent-gated crash-safe wipe (requires exact confirmation phrase)."""
        self._reject_incognito("wipe")
        with self._locked_operation():
            try:
                res = _wipe_memory(
                    self.base_dir,
                    confirmation=confirmation,
                    include_backups=include_backups,
                    backups_dir=Path(backups_dir) if backups_dir is not None else None,
                    key_manager=self._key_manager,
                    db=self._db,
                    vectors=self._vectors,
                )
            except Exception:
                self._is_open = self._db.is_open and self._vectors.is_open
                raise
            self._is_open = False
            self._session_ids.clear()
            return res

    def inspect_status(self, *, verify: bool = False) -> dict[str, Any]:
        """Return truthful read-only status separating filesystem and crypto verification.

        Never initializes keys, creates directories, acquires write locks, or mutates DBs.
        Without `verify=True`, cryptographic state is reported as `not_checked` / `unknown`.
        """
        base_exists = self.base_dir.exists() and self.base_dir.is_dir()
        env_present = base_exists and self.envelope_path.is_file()
        prim_present = base_exists and self._primary_db_has_data()
        vec_present = base_exists and self.vector_db_path.is_file()

        interrupted_wipe = False
        restore_artifacts: list[str] = []
        rot_journal = False
        rot_temps: list[str] = []
        fs_error: str | None = None

        if base_exists:
            try:
                assert_no_reparse_point(self.base_dir)
                interrupted_wipe = detect_interrupted_wipe(self.base_dir)
                restore_artifacts = detect_interrupted_restore(self.base_dir)
                rot_journal = (self.base_dir / JOURNAL_FILENAME).exists()
                for temp_p in (
                    _rotating_vector_path(self.vector_db_path),
                    _prev_vector_path(self.vector_db_path),
                ):
                    if temp_p.exists():
                        rot_temps.append(temp_p.name)
            except (MemoryBackupError, MemoryWipeError) as exc:
                fs_error = str(exc)

        recovery_needed = bool(
            fs_error or interrupted_wipe or restore_artifacts or rot_journal or rot_temps
        )

        # A key without its database (or the reverse) means memories are missing.
        store_incomplete = env_present != prim_present

        verification: dict[str, Any]
        if not verify:
            verification = {
                "status": "not_checked",
                "integrity": "unknown",
                "decryption": "unknown",
                "consistency_ok": "unknown",
                "active_record_count": "unknown",
                "pending_delete_count": "unknown",
            }
        elif self.incognito:
            verification = {
                "status": "blocked_incognito",
                "integrity": "unknown",
                "decryption": "unknown",
                "consistency_ok": "unknown",
                "active_record_count": "unknown",
                "pending_delete_count": "unknown",
            }
        elif recovery_needed:
            verification = {
                "status": "blocked_recovery_required",
                "integrity": "unknown",
                "decryption": "unknown",
                "consistency_ok": "unknown",
                "active_record_count": "unknown",
                "pending_delete_count": "unknown",
            }
        elif not env_present or not prim_present or not vec_present:
            verification = {
                "status": "uninitialized_or_incomplete",
                "integrity": "unknown",
                "decryption": "unknown",
                "consistency_ok": "unknown",
                "active_record_count": "unknown",
                "pending_delete_count": "unknown",
            }
        else:
            opened_here = False
            try:
                if not self._is_open:
                    opened_here = True
                    self._key_manager.unlock()
                    self._db.open()
                    self._vectors.open()
                p_chk = self._db.integrity_check()
                v_chk = self._vectors.integrity_check()
                pending = self._db.pending_delete_ids()
                active_pairs = self._db.list_id_hmac_pairs()
                vec_pairs = self._vectors.list_id_hmac_pairs()
                _, unreadable = self._db.read_active()
                consistency_ok = (
                    p_chk["ok"]
                    and v_chk["ok"]
                    and not pending
                    and not unreadable
                    and active_pairs == vec_pairs
                )
                verification = {
                    "status": "verified" if consistency_ok else "degraded",
                    "integrity": "ok" if (p_chk["ok"] and v_chk["ok"]) else "failed",
                    "decryption": "failed" if unreadable else "ok",
                    "consistency_ok": consistency_ok,
                    "active_record_count": len(active_pairs),
                    "pending_delete_count": len(pending),
                    "unreadable_record_count": len(unreadable),
                }
            except (
                MemoryKeyError,
                MemoryDatabaseError,
                MemoryDecryptionError,
                MemoryIntegrityError,
                MemoryValidationError,
                sqlite3.Error,
            ):
                verification = {
                    "status": "failed",
                    "integrity": "failed",
                    "decryption": "failed",
                    "consistency_ok": False,
                    "active_record_count": "unknown",
                    "pending_delete_count": "unknown",
                }
            finally:
                if opened_here:
                    self._vectors.close()
                    self._db.close()

        return {
            "ok": not recovery_needed
            and not store_incomplete
            and verification["status"] in ("not_checked", "verified"),
            "filesystem": {
                "base_dir_exists": base_exists,
                "incognito": self.incognito,
                "capability_short_term_persistence": self.allow_short_term_persistence,
                "is_open": self._is_open,
                "error": fs_error,
            },
            "key_envelope": {
                "present": env_present,
                "state": "present" if env_present else "missing",
            },
            "databases": {
                "primary_db_present": prim_present,
                "vector_db_present": vec_present,
            },
            "recovery_artifacts": {
                "recovery_required": recovery_needed or store_incomplete,
                "interrupted_wipe": interrupted_wipe,
                "interrupted_restore_artifacts": restore_artifacts,
                "rotation_journal_present": rot_journal,
                "rotation_temp_artifacts": rot_temps,
            },
            "verification": verification,
        }

    def export_memories(
        self,
        out_path: Path,
        *,
        confirm_plaintext: bool = False,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Export active decrypted memories to a plaintext JSON file (consent-gated).

        Never exports encryption keys, envelopes, nonces, HMAC secrets, deleted,
        or pending-delete records. Validates destination with `fs_safety.py`.
        """
        self._reject_incognito("export_memories")
        if confirm_plaintext is not True:
            raise MemoryConsentError(
                "Plaintext export requires explicit confirm_plaintext=True."
            )

        target = Path(out_path)
        anchor = Path(target.resolve().anchor) if target.resolve().anchor else None
        try:
            assert_no_reparse_point(target, check_parents_up_to=anchor)
        except MemoryBackupError as exc:
            raise MemoryValidationError(str(exc)) from exc

        if target.exists() and target.is_dir():
            raise MemoryValidationError("Export destination must be a file path, not a directory.")
        if target.exists() and not overwrite:
            raise MemoryValidationError(
                "Export destination already exists; pass overwrite=True to replace."
            )

        with self._locked_operation():
            self._ensure_open_for_access("export_memories")
            records, unreadable = self._db.read_active()
            self._note_unreadable(unreadable)
            export_items = [
                {
                    "memory_id": rec.memory_id,
                    "tier": rec.tier,
                    "text": rec.payload.text,
                    "category": rec.payload.category,
                    "summary": rec.payload.summary,
                    "tags": list(rec.payload.tags),
                    "source": rec.payload.source,
                    "importance": rec.importance,
                    "retention_policy": rec.retention_policy,
                    "expires_at": rec.expires_at,
                    "user_approved": rec.user_approved,
                    "privacy_level": rec.privacy_level,
                    "created_at": rec.created_at,
                    "updated_at": rec.updated_at,
                }
                for rec in sorted(records, key=lambda r: r.memory_id)
            ]
            payload: dict[str, Any] = {
                "export_format_version": 1,
                "exported_at": utc_now_iso(),
                "warning": "PLAINTEXT UNENCRYPTED EXPORT — store securely.",
                "record_count": len(export_items),
                "unreadable_memory_ids": unreadable,
                "memories": export_items,
            }
            try:
                atomic_write_json(target, payload)
            except OSError as exc:
                raise MemoryValidationError("Failed to write plaintext export file.") from exc
            restrict_envelope_permissions(target)

        logger.info("Plaintext memory export completed (count=%d).", len(export_items))
        return {
            "ok": True,
            "path": str(target),
            "record_count": len(export_items),
            "complete": not unreadable,
            "unreadable_memory_ids": unreadable,
            "plaintext_warning": "Exported file is unencrypted plaintext.",
        }

    def close(self) -> None:
        """End the session and close both databases (creates no files in incognito mode)."""
        with self._lock:
            self._delete_session_memories()
            self._close_stores()

    def _delete_session_memories(self) -> None:
        """Delete `session` memories written by this manager; other processes keep theirs."""
        ids, self._session_ids = self._session_ids, set()
        if not ids or not self.envelope_path.exists():
            return
        try:
            with self._locked_operation():
                self._ensure_open("close")
                for meta in self._db.list_metadata():
                    if meta.memory_id in ids and meta.retention_policy == "session":
                        self.delete(meta.memory_id)
        except (SamMemoryError, OSError, sqlite3.Error) as exc:
            # Closing must not fail; the default expiry still removes them later.
            logger.warning("Session memories not deleted at close (%s).", type(exc).__name__)

    def _close_stores(self) -> None:
        with self._lock:
            if not self._is_open and not self._db.is_open:
                return
            try:
                self._vectors.close()
            finally:
                try:
                    self._db.close()
                finally:
                    self._is_open = False

    def __enter__(self) -> MemoryManager:
        self.open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _index_record(self, record: MemoryRecord) -> tuple[IndexStatus, str | None]:
        try:
            vec = self._embedder.embed(_embed_text_for_payload(record.payload))
            self._vectors.upsert(
                record.memory_id,
                vec,
                payload_hmac=record.payload_hmac,
                model_id=self._embedder.model_id,
                dim=self._embedder.dim,
            )
            return "indexed", None
        except (
            MemoryDatabaseError,
            MemoryValidationError,
            MemoryEncryptionError,
            MemoryDecryptionError,
            MemoryIntegrityError,
            MemoryKeyError,
        ) as exc:
            logger.warning(
                "Vector indexing degraded for a memory record (%s); recovery required.",
                type(exc).__name__,
            )
            return (
                "degraded",
                "Primary memory saved, but vector index update failed; run reconcile().",
            )

    def create(
        self,
        payload: MemoryPayload,
        *,
        tier: str = "short_term",
        importance: float = 0.5,
        retention_policy: str | None = None,
        expires_at: str | None = None,
        user_approved: bool = False,
        privacy_level: str = "private",
        memory_id: str | None = None,
    ) -> CreateResult:
        """Persist a memory record after consent checks; report degraded indexing explicitly.

        Short-term memories expire after 24 hours unless `expires_at` is given or
        `retention_policy="keep"`. `session` memories are also deleted by `close()`.
        """
        self._reject_incognito("create")
        self._enforce_write_consent(tier=tier, user_approved=user_approved)
        if tier == "short_term" and retention_policy != "keep" and expires_at is None:
            expires_at = _default_expiry()
        with self._locked_operation():
            self._ensure_open("create")
            record = self._db.create(
                payload,
                tier=tier,
                importance=importance,
                retention_policy=retention_policy,
                expires_at=expires_at,
                user_approved=user_approved,
                privacy_level=privacy_level,
                memory_id=memory_id,
            )
            if record.retention_policy == "session":
                self._session_ids.add(record.memory_id)
            status, hint = self._index_record(record)
            return CreateResult(record=record, index_status=status, recovery_hint=hint)

    def get(self, memory_id: str) -> MemoryRecord:
        """Fetch an active, decrypted, integrity-verified record from authoritative DB."""
        self._reject_incognito("get")
        with self._locked_operation():
            self._ensure_open_for_access("get")
            return self._db.get(memory_id)

    def list_active(self, *, tier: str | None = None, limit: int = 100) -> list[MemoryRecord]:
        """List readable active records; `last_unreadable_ids` names any damaged ones."""
        self._reject_incognito("list_active")
        with self._locked_operation():
            self._ensure_open_for_access("list_active")
            records, unreadable = self._db.read_active(tier=tier, limit=limit)
            self._note_unreadable(unreadable)
            return records

    def update(
        self,
        memory_id: str,
        payload: MemoryPayload,
        *,
        importance: float | None = None,
        privacy_level: str | None = None,
        retention_policy: str | None = None,
        expires_at: str | None = None,
        update_expires_at: bool = False,
    ) -> UpdateResult:
        """Update authoritative primary record and refresh its vector entry.

        Changing `retention_policy` also resets the expiry unless `update_expires_at` is
        set: `keep` removes it, and `ttl` / `session` start a new 24 hours.
        """
        self._reject_incognito("update")
        with self._locked_operation():
            self._ensure_open_for_access("update")
            if retention_policy is not None and not update_expires_at:
                update_expires_at = True
                is_short_term = self._db.get(memory_id).tier == "short_term"
                expires_at = (
                    _default_expiry() if is_short_term and retention_policy != "keep" else None
                )
            record = self._db.update(
                memory_id,
                payload,
                importance=importance,
                privacy_level=privacy_level,
                retention_policy=retention_policy,
                expires_at=expires_at,
                update_expires_at=update_expires_at,
            )
            if retention_policy == "session":
                self._session_ids.add(record.memory_id)
            status, hint = self._index_record(record)
            return UpdateResult(record=record, index_status=status, recovery_hint=hint)

    def _safe_delete_vector(self, memory_id: str) -> tuple[bool, bool]:
        """Delete vector entry and verify absence. Returns `(existed_or_deleted, confirmed)`."""
        try:
            existed = self._vectors.delete(memory_id)
            remaining = memory_id in self._vectors.list_id_hmac_pairs()
            return existed, not remaining
        except (MemoryDatabaseError, MemoryKeyError, MemoryValidationError) as exc:
            logger.warning(
                "Vector deletion failed during two-phase delete (%s).",
                type(exc).__name__,
            )
            return False, False

    def delete(self, memory_id: str) -> DeleteResult:
        """Two-phase delete: pending_delete -> vector delete -> primary hard delete -> verify."""
        self._reject_incognito("delete")
        with self._locked_operation():
            self._ensure_open("delete")
            marked = self._db.mark_pending_delete(memory_id)
            if not marked:
                # Also clean any orphaned vector entry for this ID if present.
                vec_existed, vec_absent = self._safe_delete_vector(memory_id)
                if not vec_absent:
                    return DeleteResult(
                        memory_id=memory_id,
                        status="partial",
                        vector_deleted=False,
                        primary_deleted=True,
                    )
                if vec_existed:
                    return DeleteResult(
                        memory_id=memory_id,
                        status="deleted",
                        vector_deleted=True,
                        primary_deleted=True,
                    )
                return DeleteResult(
                    memory_id=memory_id,
                    status="not_found",
                    vector_deleted=False,
                    primary_deleted=False,
                )

            _, vec_absent = self._safe_delete_vector(memory_id)
            if not vec_absent:
                return DeleteResult(
                    memory_id=memory_id,
                    status="partial",
                    vector_deleted=False,
                    primary_deleted=False,
                )

            try:
                self._db.hard_delete(memory_id)
            except MemoryDatabaseError as exc:
                logger.warning(
                    "Primary hard_delete failed after vector delete (%s).",
                    type(exc).__name__,
                )
                return DeleteResult(
                    memory_id=memory_id,
                    status="partial",
                    vector_deleted=True,
                    primary_deleted=False,
                )

            still_primary = memory_id in self._db.pending_delete_ids()
            if not still_primary:
                try:
                    self._db.get(memory_id, include_pending_delete=True)
                    still_primary = True
                except MemoryNotFoundError:
                    still_primary = False

            if not still_primary and vec_absent:
                return DeleteResult(
                    memory_id=memory_id,
                    status="deleted",
                    vector_deleted=True,
                    primary_deleted=True,
                )
            return DeleteResult(
                memory_id=memory_id,
                status="partial",
                vector_deleted=vec_absent,
                primary_deleted=not still_primary,
            )

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        min_score: float = 0.0,
        tier: str | None = None,
        allow_lexical_fallback: bool = True,
    ) -> list[SearchResult]:
        """Hybrid lexical + vector search validated against authoritative primary DB."""
        self._reject_incognito("search")
        if not isinstance(query, str) or not query.strip():
            raise MemoryValidationError("Search query must be a non-empty string.")
        if top_k < 1:
            return []

        with self._locked_operation():
            self._ensure_open_for_access("search")
            self.last_unreadable_ids = ()
            active_hmacs = self._db.list_id_hmac_pairs()
            if not active_hmacs:
                return []

            query_tokens = _tokenize(query)
            vector_scores: dict[str, float] = {}
            vector_available = True

            try:
                q_vec = self._embedder.embed(query)
                matches = self._vectors.search(
                    q_vec,
                    top_k=max(top_k * 3, 25),
                    min_score=-1.0,
                    active_id_hmacs=active_hmacs,
                    model_id=self._embedder.model_id,
                    dim=self._embedder.dim,
                )
                vector_scores = {m.memory_id: m.score for m in matches}
            except (
                MemoryDatabaseError,
                MemoryValidationError,
                MemoryDecryptionError,
                MemoryIntegrityError,
                MemoryKeyError,
            ) as exc:
                vector_available = False
                logger.warning(
                    "Vector search unavailable (%s); checking lexical fallback.",
                    type(exc).__name__,
                )
                if not allow_lexical_fallback:
                    raise

            results: list[SearchResult] = []
            if vector_available:
                candidate_ids = set(vector_scores.keys())
                # If index is partially degraded/missing entries, also scan active records.
                if len(vector_scores) < len(active_hmacs) and allow_lexical_fallback:
                    candidate_ids.update(active_hmacs.keys())
            else:
                candidate_ids = set(active_hmacs.keys())

            unreadable: list[str] = []
            for mid in sorted(candidate_ids):
                try:
                    record = self._db.get(mid)
                except MemoryNotFoundError:
                    continue
                except UNREADABLE_RECORD_ERRORS:
                    unreadable.append(mid)
                    continue
                if tier is not None and record.tier != tier:
                    continue
                lex_score = _lexical_overlap_score(query, query_tokens, record)
                if vector_available and mid in vector_scores:
                    vec_score = max(0.0, vector_scores[mid])
                    combined = min(1.0, 0.7 * vec_score + 0.3 * lex_score)
                    source: SearchSource = "hybrid" if lex_score > 0.0 else "vector"
                else:
                    if not allow_lexical_fallback:
                        continue
                    vec_score = 0.0
                    combined = lex_score
                    source = "lexical_fallback"

                if combined > 0.0 and combined >= float(min_score):
                    results.append(
                        SearchResult(
                            record=record,
                            score=combined,
                            lexical_score=lex_score,
                            vector_score=vec_score,
                            source=source,
                        )
                    )

            self._note_unreadable(unreadable)
            results.sort(key=lambda r: (-r.score, r.record.memory_id))
            return results[: int(top_k)]

    def reconcile(self) -> ReconcileReport:
        """Finish pending deletes, purge expired rows, and repair vector index drift."""
        self._reject_incognito("reconcile")
        with self._locked_operation():
            self._ensure_open("reconcile")

            pending_finished = 0
            pending_failed = 0
            for mid in self._db.pending_delete_ids():
                res = self.delete(mid)
                if res.status == "deleted":
                    pending_finished += 1
                else:
                    pending_failed += 1

            expired_purged = len(self._purge_expired())

            _, unreadable = self._db.read_active()
            self._note_unreadable(unreadable)
            all_pairs = self._db.list_id_hmac_pairs()
            # An unreadable record cannot be re-indexed, but its vector is not an orphan.
            primary_pairs = {k: v for k, v in all_pairs.items() if k not in unreadable}
            vector_pairs = self._vectors.list_id_hmac_pairs()

            orphans_removed = 0
            for mid in list(vector_pairs.keys()):
                if mid not in all_pairs:
                    _, absent = self._safe_delete_vector(mid)
                    if absent:
                        orphans_removed += 1

            stale_reindexed = 0
            missing_reindexed = 0
            corrupt_reindexed = 0

            for mid, expected_hmac in primary_pairs.items():
                if mid not in vector_pairs:
                    rec = self._db.get(mid)
                    status, _ = self._index_record(rec)
                    if status == "indexed":
                        missing_reindexed += 1
                elif vector_pairs[mid] != expected_hmac:
                    rec = self._db.get(mid)
                    status, _ = self._index_record(rec)
                    if status == "indexed":
                        stale_reindexed += 1
                else:
                    # Verify encrypted vector integrity so corrupt blobs are repaired.
                    try:
                        self._vectors.get(mid, expected_payload_hmac=expected_hmac)
                    except (
                        MemoryDecryptionError,
                        MemoryIntegrityError,
                        MemoryValidationError,
                    ):
                        rec = self._db.get(mid)
                        status, _ = self._index_record(rec)
                        if status == "indexed":
                            corrupt_reindexed += 1

            return ReconcileReport(
                pending_deletes_finished=pending_finished,
                pending_deletes_failed=pending_failed,
                expired_purged=expired_purged,
                orphans_removed=orphans_removed,
                stale_reindexed=stale_reindexed,
                missing_reindexed=missing_reindexed,
                corrupt_vectors_reindexed=corrupt_reindexed,
                index_rebuilt=False,
                unreadable_records=len(unreadable),
            )

    def rebuild_index(self) -> int:
        """Rebuild all vector entries from the authoritative primary database."""
        self._reject_incognito("rebuild_index")
        with self._locked_operation():
            self._ensure_open("rebuild_index")
            primary_pairs = self._db.list_id_hmac_pairs()
            vector_pairs = self._vectors.list_id_hmac_pairs()

            for mid in list(vector_pairs.keys()):
                if mid not in primary_pairs:
                    self._safe_delete_vector(mid)

            rebuilt = 0
            records, unreadable = self._db.read_active()
            self._note_unreadable(unreadable)
            for rec in sorted(records, key=lambda r: r.memory_id):
                vec = self._embedder.embed(_embed_text_for_payload(rec.payload))
                self._vectors.upsert(
                    rec.memory_id,
                    vec,
                    payload_hmac=rec.payload_hmac,
                    model_id=self._embedder.model_id,
                    dim=self._embedder.dim,
                )
                rebuilt += 1
            return rebuilt

    def verify_consistency(self) -> dict[str, Any]:
        """Read-only consistency audit across primary DB and vector index."""
        self._reject_incognito("verify_consistency")
        with self._locked_operation():
            self._ensure_open("verify_consistency")
            pending_ids = self._db.pending_delete_ids()
            primary_pairs = self._db.list_id_hmac_pairs()
            vector_pairs = self._vectors.list_id_hmac_pairs()

            orphan_count = sum(1 for mid in vector_pairs if mid not in primary_pairs)
            missing_count = sum(1 for mid in primary_pairs if mid not in vector_pairs)
            stale_count = sum(
                1
                for mid, ph in primary_pairs.items()
                if mid in vector_pairs and vector_pairs[mid] != ph
            )
            _, unreadable = self._db.read_active()
            corrupt_count = 0
            for mid, ph in primary_pairs.items():
                if mid in vector_pairs and vector_pairs[mid] == ph:
                    try:
                        self._vectors.get(mid, expected_payload_hmac=ph)
                    except (
                        MemoryDecryptionError,
                        MemoryIntegrityError,
                        MemoryValidationError,
                    ):
                        corrupt_count += 1

            p_chk = self._db.integrity_check()
            v_chk = self._vectors.integrity_check()
            ok = (
                p_chk["ok"]
                and v_chk["ok"]
                and not pending_ids
                and orphan_count == 0
                and missing_count == 0
                and stale_count == 0
                and corrupt_count == 0
                and not unreadable
            )
            return {
                "ok": ok,
                "pending_delete_count": len(pending_ids),
                "orphan_vector_count": orphan_count,
                "missing_vector_count": missing_count,
                "stale_vector_count": stale_count,
                "corrupt_vector_count": corrupt_count,
                "unreadable_record_count": len(unreadable),
                "primary_integrity": p_chk["ok"],
                "vector_integrity": v_chk["ok"],
                "primary_generation_id": p_chk["generation_id"],
                "vector_generation_id": v_chk["generation_id"],
            }
