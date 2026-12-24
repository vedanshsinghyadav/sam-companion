"""Encrypted SQLite primary memory store for SAM V3 (Milestone 3).

Design invariants:
- SQLite is the authoritative source of truth (WAL mode, foreign keys ON, FULL sync).
- Memory text, summaries, categories, tags, and sources are ALWAYS encrypted via
  M2's `KeyManager` (AES-256-GCM + domain-separated AAD) and integrity-checked via
  keyed HMAC-SHA256. Never stored in plaintext.
- Only minimal operational metadata is stored in plaintext columns.
- Audit events store HMAC(memory_id) and event codes only — zero raw content or input.
- Monotonic `generation_id` increments on every committed mutation for future
  generation-locked cross-database backups.
- Missing keys or corrupt databases ALWAYS fail closed (no silent overwrite/recreation).
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sam.memory.crypto import KeyManager
from sam.memory.errors import (
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryValidationError,
)
from sam.memory.models import (
    ALLOWED_RELATIONS,
    MEMORY_SCHEMA_VERSION,
    MemoryMetadata,
    MemoryPayload,
    MemoryRecord,
    build_memory_aad,
    contains_secret_like_material,
    utc_now_iso,
    validate_iso_utc,
    validate_memory_id,
    validate_record_options,
)

_MIGRATION_V1_SQL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS memory_meta (
        meta_key TEXT PRIMARY KEY,
        meta_value TEXT NOT NULL
    )
    """,
    """
    INSERT OR IGNORE INTO memory_meta (meta_key, meta_value)
    VALUES ('generation_id', '0')
    """,
    """
    CREATE TABLE IF NOT EXISTS memories (
        memory_id TEXT PRIMARY KEY,
        tier TEXT NOT NULL CHECK (tier IN ('short_term', 'long_term')),
        importance REAL NOT NULL DEFAULT 0.5 CHECK (importance BETWEEN 0.0 AND 1.0),
        retention_policy TEXT NOT NULL CHECK (retention_policy IN ('session', 'ttl', 'keep')),
        expires_at TEXT,
        user_approved INTEGER NOT NULL CHECK (user_approved IN (0, 1)),
        privacy_level TEXT NOT NULL CHECK (privacy_level IN ('private', 'sensitive')),
        delete_state TEXT NOT NULL DEFAULT 'active' CHECK (
            delete_state IN ('active', 'pending_delete')
        ),
        key_version INTEGER NOT NULL CHECK (key_version >= 1),
        schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
        payload_nonce BLOB NOT NULL,
        payload_ciphertext BLOB NOT NULL,
        payload_hmac BLOB NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_memories_tier_state
    ON memories (tier, delete_state)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_memories_expires
    ON memories (expires_at)
    WHERE expires_at IS NOT NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS memory_relations (
        source_id TEXT NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
        target_id TEXT NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
        relation_type TEXT NOT NULL CHECK (
            relation_type IN ('relates_to', 'updates', 'supersedes', 'references')
        ),
        created_at TEXT NOT NULL,
        PRIMARY KEY (source_id, target_id, relation_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS memory_audit_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        memory_id_hmac BLOB,
        action TEXT NOT NULL,
        outcome TEXT NOT NULL CHECK (outcome IN ('ok', 'failed', 'partial')),
        error_code TEXT,
        created_at TEXT NOT NULL
    )
    """,
)

_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = ((1, _MIGRATION_V1_SQL),)


def _migration_checksum(statements: tuple[str, ...]) -> str:
    joined = "\n;\n".join(s.strip() for s in statements)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


# Raised when a stored row cannot be decrypted, authenticated, or parsed.
UNREADABLE_RECORD_ERRORS = (
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryValidationError,
)


class MemoryDatabase:
    """Thread-safe encrypted SQLite primary memory store."""

    def __init__(self, db_path: Path, key_manager: KeyManager) -> None:
        self.db_path = db_path
        self.key_manager = key_manager
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise MemoryDatabaseError("MemoryDatabase is closed; call open() first.")
        return self._conn

    def _require_unlocked_keys(self) -> int:
        if not self.key_manager.is_unlocked:
            raise MemoryKeyError("KeyManager must be unlocked before accessing MemoryDatabase.")
        return self.key_manager.active_key_version

    def open(self) -> None:
        """Open SQLite DB, verify integrity, configure WAL/FK, and run safe migrations."""
        with self._lock:
            if self._conn is not None:
                return
            self._require_unlocked_keys()
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            existed_before = self.db_path.exists()

            conn: sqlite3.Connection | None = None
            try:
                conn = sqlite3.connect(
                    str(self.db_path),
                    timeout=5.0,
                    isolation_level=None,  # explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK
                    check_same_thread=False,
                )
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("PRAGMA synchronous = FULL")
                conn.execute("PRAGMA busy_timeout = 5000")
            except sqlite3.Error as exc:
                if conn is not None:
                    conn.close()  # Otherwise Windows keeps the damaged file locked.
                raise MemoryDatabaseError("Failed to open SQLite memory database.") from exc

            try:
                if existed_before:
                    chk = conn.execute("PRAGMA integrity_check").fetchone()
                    if chk is None or chk[0] != "ok":
                        raise MemoryDatabaseError("SQLite integrity check failed on existing DB.")
                self._apply_migrations(conn)
            except Exception:
                conn.close()
                raise

            self._conn = conn

    def _apply_migrations(self, conn: sqlite3.Connection) -> None:
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL,
                    checksum TEXT NOT NULL
                )
                """
            )
            applied = {
                int(row["version"]): str(row["checksum"])
                for row in conn.execute("SELECT version, checksum FROM schema_migrations")
            }
            for version, statements in _MIGRATIONS:
                expected_cs = _migration_checksum(statements)
                if version in applied:
                    if applied[version] != expected_cs:
                        raise MemoryDatabaseError(
                            f"Migration v{version} checksum mismatch on existing database."
                        )
                    continue
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, checksum) "
                    "VALUES (?, ?, ?)",
                    (version, utc_now_iso(), expected_cs),
                )
            conn.execute("COMMIT")
        except MemoryDatabaseError:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MemoryDatabaseError("Database migration failed and was rolled back.") from exc

    def close(self) -> None:
        """Close the SQLite connection cleanly."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    def __enter__(self) -> MemoryDatabase:
        self.open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _bump_generation(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT meta_value FROM memory_meta WHERE meta_key = 'generation_id'"
        ).fetchone()
        current = int(row["meta_value"]) if row is not None else 0
        nxt = current + 1
        conn.execute(
            "INSERT INTO memory_meta (meta_key, meta_value) VALUES ('generation_id', ?) "
            "ON CONFLICT(meta_key) DO UPDATE SET meta_value = excluded.meta_value",
            (str(nxt),),
        )
        return nxt

    def _log_audit(
        self,
        conn: sqlite3.Connection,
        *,
        memory_id: str | None,
        action: str,
        outcome: str,
        error_code: str | None = None,
    ) -> None:
        id_mac = (
            self.key_manager.compute_integrity_mac(memory_id.encode("utf-8"))
            if memory_id is not None
            else None
        )
        conn.execute(
            "INSERT INTO memory_audit_events "
            "(memory_id_hmac, action, outcome, error_code, created_at) VALUES (?, ?, ?, ?, ?)",
            (id_mac, action, outcome, error_code, utc_now_iso()),
        )

    @property
    def generation_id(self) -> int:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT meta_value FROM memory_meta WHERE meta_key = 'generation_id'"
            ).fetchone()
            return int(row["meta_value"]) if row is not None else 0

    def schema_version(self) -> int:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"]) if row is not None and row["v"] is not None else 0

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
        reject_secret_like: bool = True,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> MemoryRecord:
        """Encrypt and insert a new memory row atomically.

        `created_at` / `updated_at` default to now; backups pass the original dates.
        """
        if not isinstance(payload, MemoryPayload):
            raise MemoryValidationError("payload must be a MemoryPayload instance.")
        if reject_secret_like and contains_secret_like_material(payload.text):
            raise MemoryValidationError("Refusing to store secret-like credential material.")

        resolved_retention = retention_policy or ("keep" if tier == "long_term" else "ttl")
        norm_expires = validate_record_options(
            tier=tier,
            importance=importance,
            retention_policy=resolved_retention,
            expires_at=expires_at,
            privacy_level=privacy_level,
        )
        if tier == "long_term" and not user_approved:
            raise MemoryConsentError("Long-term memory requires explicit user_approved=True.")

        mid = validate_memory_id(memory_id) if memory_id is not None else str(uuid.uuid4())
        created = validate_iso_utc(created_at, "created_at") or utc_now_iso()
        updated = validate_iso_utc(updated_at, "updated_at") or created

        with self._lock:
            conn = self._require_conn()
            key_version = self._require_unlocked_keys()
            aad = build_memory_aad(
                schema_version=MEMORY_SCHEMA_VERSION,
                key_version=key_version,
                memory_id=mid,
                tier=tier,
                privacy_level=privacy_level,
            )
            canonical = payload.to_canonical_bytes()
            encrypted = self.key_manager.encrypt_content(canonical, aad)
            mac = self.key_manager.compute_integrity_mac(canonical)

            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO memories (
                        memory_id, tier, importance, retention_policy, expires_at,
                        user_approved, privacy_level, delete_state, key_version,
                        schema_version, payload_nonce, payload_ciphertext, payload_hmac,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        tier,
                        float(importance),
                        resolved_retention,
                        norm_expires,
                        1 if user_approved else 0,
                        privacy_level,
                        key_version,
                        MEMORY_SCHEMA_VERSION,
                        encrypted.nonce,
                        encrypted.ciphertext,
                        mac,
                        created,
                        updated,
                    ),
                )
                self._bump_generation(conn)
                self._log_audit(conn, memory_id=mid, action="create", outcome="ok")
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError(
                    f"Memory '{mid}' already exists or failed checks."
                ) from exc
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to insert memory record.") from exc

        return MemoryRecord(
            memory_id=mid,
            tier=tier,
            payload=payload,
            importance=float(importance),
            retention_policy=resolved_retention,
            expires_at=norm_expires,
            user_approved=bool(user_approved),
            privacy_level=privacy_level,
            delete_state="active",
            key_version=key_version,
            schema_version=MEMORY_SCHEMA_VERSION,
            payload_hmac=mac,
            created_at=created,
            updated_at=updated,
        )

    def _row_to_record(self, row: sqlite3.Row) -> MemoryRecord:
        self._require_unlocked_keys()
        row_kv = int(row["key_version"])
        aad = build_memory_aad(
            schema_version=int(row["schema_version"]),
            key_version=row_kv,
            memory_id=str(row["memory_id"]),
            tier=str(row["tier"]),
            privacy_level=str(row["privacy_level"]),
        )
        plaintext = self.key_manager.decrypt_content_with_version(
            bytes(row["payload_nonce"]),
            bytes(row["payload_ciphertext"]),
            aad,
            row_kv,
        )
        self.key_manager.require_integrity_mac_with_version(
            plaintext,
            bytes(row["payload_hmac"]),
            row_kv,
        )
        payload = MemoryPayload.from_canonical_bytes(plaintext)
        return MemoryRecord(
            memory_id=str(row["memory_id"]),
            tier=str(row["tier"]),
            payload=payload,
            importance=float(row["importance"]),
            retention_policy=str(row["retention_policy"]),
            expires_at=str(row["expires_at"]) if row["expires_at"] is not None else None,
            user_approved=bool(row["user_approved"]),
            privacy_level=str(row["privacy_level"]),
            delete_state=str(row["delete_state"]),
            key_version=int(row["key_version"]),
            schema_version=int(row["schema_version"]),
            payload_hmac=bytes(row["payload_hmac"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _row_to_metadata(self, row: sqlite3.Row) -> MemoryMetadata:
        return MemoryMetadata(
            memory_id=str(row["memory_id"]),
            tier=str(row["tier"]),
            importance=float(row["importance"]),
            retention_policy=str(row["retention_policy"]),
            expires_at=str(row["expires_at"]) if row["expires_at"] is not None else None,
            user_approved=bool(row["user_approved"]),
            privacy_level=str(row["privacy_level"]),
            delete_state=str(row["delete_state"]),
            key_version=int(row["key_version"]),
            schema_version=int(row["schema_version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def get(self, memory_id: str, *, include_pending_delete: bool = False) -> MemoryRecord:
        """Fetch, decrypt, and integrity-verify a single memory record."""
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            row = conn.execute("SELECT * FROM memories WHERE memory_id = ?", (mid,)).fetchone()
            if row is None:
                raise MemoryNotFoundError(f"Memory '{mid}' not found.")
            if not include_pending_delete and row["delete_state"] != "active":
                raise MemoryNotFoundError(f"Memory '{mid}' is pending deletion.")
            try:
                return self._row_to_record(row)
            except (MemoryDecryptionError, MemoryIntegrityError):
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    self._log_audit(
                        conn,
                        memory_id=mid,
                        action="read",
                        outcome="failed",
                        error_code="mem_decrypt_failed",
                    )
                    conn.execute("COMMIT")
                except sqlite3.Error:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                raise

    def list_active(self, *, tier: str | None = None, limit: int = 100) -> list[MemoryRecord]:
        """Return active decrypted memory records (never returns `pending_delete` rows)."""
        if limit < 1:
            return []
        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            if tier is not None:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE delete_state = 'active' AND tier = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (tier, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE delete_state = 'active' "
                    "ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._row_to_record(row) for row in rows]

    def read_active(
        self, *, tier: str | None = None, limit: int = 1_000_000
    ) -> tuple[list[MemoryRecord], list[str]]:
        """Like `list_active()`, but return `(records, unreadable_ids)` instead of failing.

        One damaged row must not hide every healthy memory. Callers must report the IDs.
        """
        if limit < 1:
            return [], []
        records: list[MemoryRecord] = []
        unreadable: list[str] = []
        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            rows = conn.execute(
                "SELECT * FROM memories WHERE delete_state = 'active' "
                "AND (? IS NULL OR tier = ?) ORDER BY created_at DESC LIMIT ?",
                (tier, tier, int(limit)),
            ).fetchall()
            for row in rows:
                try:
                    records.append(self._row_to_record(row))
                except UNREADABLE_RECORD_ERRORS:
                    unreadable.append(str(row["memory_id"]))
        return records, sorted(unreadable)

    def list_metadata(self, *, include_pending_delete: bool = False) -> list[MemoryMetadata]:
        """Return operational-only metadata without decrypting payloads."""
        with self._lock:
            conn = self._require_conn()
            if include_pending_delete:
                rows = conn.execute(
                    "SELECT memory_id, tier, importance, retention_policy, expires_at, "
                    "user_approved, privacy_level, delete_state, key_version, schema_version, "
                    "created_at, updated_at FROM memories ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT memory_id, tier, importance, retention_policy, expires_at, "
                    "user_approved, privacy_level, delete_state, key_version, schema_version, "
                    "created_at, updated_at FROM memories WHERE delete_state = 'active' "
                    "ORDER BY created_at DESC"
                ).fetchall()
            return [self._row_to_metadata(r) for r in rows]

    def list_id_hmac_pairs(self) -> dict[str, bytes]:
        """Return `{memory_id: payload_hmac}` for all active rows (for index/backup checks)."""
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT memory_id, payload_hmac FROM memories WHERE delete_state = 'active'"
            ).fetchall()
            return {str(r["memory_id"]): bytes(r["payload_hmac"]) for r in rows}

    def pending_delete_ids(self) -> list[str]:
        """Return IDs of rows marked `pending_delete`."""
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT memory_id FROM memories WHERE delete_state = 'pending_delete'"
            ).fetchall()
            return [str(r["memory_id"]) for r in rows]

    def distinct_key_versions(self) -> set[int]:
        """Return distinct `key_version` values currently stored in `memories`."""
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute("SELECT DISTINCT key_version FROM memories").fetchall()
            return {int(r["key_version"]) for r in rows}

    def reencrypt_all(self, new_key_version: int) -> dict[str, Any]:
        """Atomically re-encrypt every row (active + pending_delete) to `new_key_version`.

        Preserves all operational metadata and timestamps. Rolls back the entire
        transaction if any record fails decryption, HMAC verification, encryption,
        or SQLite update. Does NOT modify or drop retiring DEKs.
        """
        if (
            isinstance(new_key_version, bool)
            or not isinstance(new_key_version, int)
            or new_key_version < 1
        ):
            raise MemoryKeyError("new_key_version must be a positive integer.")

        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            if new_key_version not in self.key_manager.available_key_versions:
                raise MemoryKeyError(
                    f"Target key version {new_key_version} is not available in KeyManager."
                )

            count = 0
            try:
                conn.execute("BEGIN IMMEDIATE")
                rows = conn.execute(
                    "SELECT memory_id, tier, privacy_level, key_version, schema_version, "
                    "payload_nonce, payload_ciphertext, payload_hmac FROM memories"
                ).fetchall()

                for row in rows:
                    mid = str(row["memory_id"])
                    tier = str(row["tier"])
                    privacy_level = str(row["privacy_level"])
                    old_kv = int(row["key_version"])
                    schema_version = int(row["schema_version"])

                    old_aad = build_memory_aad(
                        schema_version=schema_version,
                        key_version=old_kv,
                        memory_id=mid,
                        tier=tier,
                        privacy_level=privacy_level,
                    )
                    plaintext = self.key_manager.decrypt_content_with_version(
                        bytes(row["payload_nonce"]),
                        bytes(row["payload_ciphertext"]),
                        old_aad,
                        old_kv,
                    )
                    self.key_manager.require_integrity_mac_with_version(
                        plaintext,
                        bytes(row["payload_hmac"]),
                        old_kv,
                    )

                    new_aad = build_memory_aad(
                        schema_version=schema_version,
                        key_version=new_key_version,
                        memory_id=mid,
                        tier=tier,
                        privacy_level=privacy_level,
                    )
                    encrypted = self.key_manager.encrypt_content_with_version(
                        plaintext,
                        new_aad,
                        new_key_version,
                    )
                    new_mac = self.key_manager.compute_integrity_mac_with_version(
                        plaintext,
                        new_key_version,
                    )
                    conn.execute(
                        "UPDATE memories SET key_version = ?, payload_nonce = ?, "
                        "payload_ciphertext = ?, payload_hmac = ? WHERE memory_id = ?",
                        (
                            new_key_version,
                            encrypted.nonce,
                            encrypted.ciphertext,
                            new_mac,
                            mid,
                        ),
                    )
                    count += 1

                new_gen = self._bump_generation(conn)
                self._log_audit(conn, memory_id=None, action="reencrypt_all", outcome="ok")
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Database re-encryption failed and rolled back.") from exc
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

            try:
                chk_row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                checkpoint = (
                    (int(chk_row[0]), int(chk_row[1]), int(chk_row[2]))
                    if chk_row is not None
                    else (1, 0, 0)
                )
            except sqlite3.Error as exc:
                raise MemoryDatabaseError(
                    "Re-encryption committed, but WAL checkpoint failed."
                ) from exc

            return {
                "reencrypted_count": count,
                "target_key_version": new_key_version,
                "generation_id": new_gen,
                "checkpoint": checkpoint,
                "checkpoint_ok": checkpoint[0] == 0,
            }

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
        reject_secret_like: bool = True,
    ) -> MemoryRecord:
        """Re-encrypt and update an existing active memory row atomically."""
        mid = validate_memory_id(memory_id)
        if not isinstance(payload, MemoryPayload):
            raise MemoryValidationError("payload must be a MemoryPayload instance.")
        if reject_secret_like and contains_secret_like_material(payload.text):
            raise MemoryValidationError("Refusing to store secret-like credential material.")

        with self._lock:
            conn = self._require_conn()
            key_version = self._require_unlocked_keys()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT * FROM memories WHERE memory_id = ? AND delete_state = 'active'",
                    (mid,),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    raise MemoryNotFoundError(f"Active memory '{mid}' not found.")

                tier = str(row["tier"])
                new_importance = float(row["importance"] if importance is None else importance)
                new_privacy = str(row["privacy_level"] if privacy_level is None else privacy_level)
                new_retention = str(
                    row["retention_policy"] if retention_policy is None else retention_policy
                )
                new_expires = expires_at if update_expires_at else row["expires_at"]
                norm_expires = validate_record_options(
                    tier=tier,
                    importance=new_importance,
                    retention_policy=new_retention,
                    expires_at=new_expires,
                    privacy_level=new_privacy,
                )

                aad = build_memory_aad(
                    schema_version=MEMORY_SCHEMA_VERSION,
                    key_version=key_version,
                    memory_id=mid,
                    tier=tier,
                    privacy_level=new_privacy,
                )
                canonical = payload.to_canonical_bytes()
                encrypted = self.key_manager.encrypt_content(canonical, aad)
                mac = self.key_manager.compute_integrity_mac(canonical)
                now = utc_now_iso()

                conn.execute(
                    """
                    UPDATE memories
                    SET importance = ?, retention_policy = ?, expires_at = ?,
                        privacy_level = ?, key_version = ?, schema_version = ?,
                        payload_nonce = ?, payload_ciphertext = ?, payload_hmac = ?,
                        updated_at = ?
                    WHERE memory_id = ?
                    """,
                    (
                        new_importance,
                        new_retention,
                        norm_expires,
                        new_privacy,
                        key_version,
                        MEMORY_SCHEMA_VERSION,
                        encrypted.nonce,
                        encrypted.ciphertext,
                        mac,
                        now,
                        mid,
                    ),
                )
                self._bump_generation(conn)
                self._log_audit(conn, memory_id=mid, action="update", outcome="ok")
                conn.execute("COMMIT")
            except (MemoryNotFoundError, MemoryValidationError):
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to update memory record.") from exc

            return MemoryRecord(
                memory_id=mid,
                tier=tier,
                payload=payload,
                importance=new_importance,
                retention_policy=new_retention,
                expires_at=norm_expires,
                user_approved=bool(row["user_approved"]),
                privacy_level=new_privacy,
                delete_state="active",
                key_version=key_version,
                schema_version=MEMORY_SCHEMA_VERSION,
                payload_hmac=mac,
                created_at=str(row["created_at"]),
                updated_at=now,
            )

    def mark_pending_delete(self, memory_id: str) -> bool:
        """Phase 1 logical deletion: immediately hides record from reads and searches."""
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "UPDATE memories SET delete_state = 'pending_delete', updated_at = ? "
                    "WHERE memory_id = ?",
                    (utc_now_iso(), mid),
                )
                if cur.rowcount > 0:
                    self._bump_generation(conn)
                    self._log_audit(conn, memory_id=mid, action="mark_delete", outcome="ok")
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed marking memory pending_delete.") from exc

    def hard_delete(self, memory_id: str) -> bool:
        """Phase 2 DB deletion: removes row (cascades relations), checkpoints WAL, verifies."""
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute("DELETE FROM memories WHERE memory_id = ?", (mid,))
                if cur.rowcount > 0:
                    self._bump_generation(conn)
                    self._log_audit(conn, memory_id=mid, action="delete", outcome="ok")
                conn.execute("COMMIT")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                check = conn.execute(
                    "SELECT 1 FROM memories WHERE memory_id = ?", (mid,)
                ).fetchone()
                return check is None and cur.rowcount > 0
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to hard-delete memory record.") from exc

    def add_relation(
        self,
        source_id: str,
        target_id: str,
        relation_type: str,
        *,
        created_at: str | None = None,
    ) -> None:
        """Link two existing memory rows with foreign-key enforcement."""
        src = validate_memory_id(source_id)
        dst = validate_memory_id(target_id)
        if src == dst:
            raise MemoryValidationError("A memory cannot relate to itself.")
        if relation_type not in ALLOWED_RELATIONS:
            raise MemoryValidationError(f"Invalid relation_type '{relation_type}'.")
        created = validate_iso_utc(created_at, "created_at") or utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT OR REPLACE INTO memory_relations "
                    "(source_id, target_id, relation_type, created_at) VALUES (?, ?, ?, ?)",
                    (src, dst, relation_type, created),
                )
                self._bump_generation(conn)
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryNotFoundError("One or both related memory IDs do not exist.") from exc
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to add memory relation.") from exc

    def get_relations(self, memory_id: str) -> list[dict[str, str]]:
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT source_id, target_id, relation_type, created_at "
                "FROM memory_relations WHERE source_id = ? OR target_id = ?",
                (mid, mid),
            ).fetchall()
            return [dict(row) for row in rows]

    def purge_expired(self, *, now_utc: datetime | None = None) -> list[str]:
        """Lazily remove expired `short_term` memories and return deleted IDs."""
        ref = (now_utc or datetime.now(tz=UTC)).astimezone(UTC).isoformat()
        with self._lock:
            conn = self._require_conn()
            expired_query = (
                "SELECT memory_id FROM memories "
                "WHERE tier = 'short_term' AND expires_at IS NOT NULL AND expires_at <= ?"
            )
            try:
                # Runs before every read, so avoid a write transaction when nothing expired.
                if conn.execute(expired_query, (ref,)).fetchone() is None:
                    return []
                conn.execute("BEGIN IMMEDIATE")
                rows = conn.execute(expired_query, (ref,)).fetchall()
                expired_ids = [str(r["memory_id"]) for r in rows]
                if expired_ids:
                    conn.executemany(
                        "DELETE FROM memories WHERE memory_id = ?",
                        [(mid,) for mid in expired_ids],
                    )
                    self._bump_generation(conn)
                conn.execute("COMMIT")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                return expired_ids
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed purging expired memories.") from exc

    def checkpoint(self) -> tuple[int, int, int]:
        """Truncate WAL file and return SQLite checkpoint tuple."""
        with self._lock:
            conn = self._require_conn()
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            return (int(row[0]), int(row[1]), int(row[2]))

    def integrity_check(self) -> dict[str, Any]:
        """Run SQLite structural integrity and foreign-key checks."""
        with self._lock:
            conn = self._require_conn()
            integrity = conn.execute("PRAGMA integrity_check").fetchall()
            fk_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
            messages = [str(r[0]) for r in integrity]
            return {
                "ok": messages == ["ok"] and len(fk_issues) == 0,
                "integrity": messages,
                "foreign_key_violations": len(fk_issues),
                "schema_version": self.schema_version(),
                "generation_id": self.generation_id,
            }

    def audit_events(self, *, limit: int = 100) -> list[dict[str, object]]:
        """Return recent privacy-safe audit events (no raw memory text)."""
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT event_id, action, outcome, error_code, created_at "
                "FROM memory_audit_events ORDER BY event_id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(row) for row in rows]
