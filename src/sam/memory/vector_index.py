"""Encrypted local SQLite vector index for SAM V3 (Milestone 4).

Design invariants:
- Separate rebuildable SQLite DB (`vector_index.sqlite`) so corruption never
  endangers authoritative `memory.sqlite`.
- Every vector is stored as AES-256-GCM encrypted float32 bytes using M2's
  `KeyManager.encrypt_vector()` (domain-separated VEK, fresh 12-byte nonce,
  vector-specific AAD) plus keyed HMAC-SHA256 (`vector_hmac`).
- Stores primary `payload_hmac` to detect stale/mismatched entries without
  storing plaintext memory content.
- Never stores plaintext embeddings, keys, or decrypted vectors in logs/errors.
- Pure Python stdlib (zero extra C++ / ML dependencies, zero GPU usage).
"""

from __future__ import annotations

import array
import hashlib
import logging
import math
import sqlite3
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sam.memory.crypto import KeyManager
from sam.memory.embeddings import cosine_similarity, normalize_vector, validate_vector
from sam.memory.errors import (
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryValidationError,
)
from sam.memory.models import utc_now_iso, validate_memory_id

logger = logging.getLogger("sam.memory.vector_index")

VECTOR_SCHEMA_VERSION = 1

_VECTOR_MIGRATION_V1_SQL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS vector_meta (
        meta_key TEXT PRIMARY KEY,
        meta_value TEXT NOT NULL
    )
    """,
    """
    INSERT OR IGNORE INTO vector_meta (meta_key, meta_value)
    VALUES ('generation_id', '0')
    """,
    """
    CREATE TABLE IF NOT EXISTS vectors (
        memory_id TEXT PRIMARY KEY,
        model_id TEXT NOT NULL,
        dim INTEGER NOT NULL CHECK (dim > 0),
        key_version INTEGER NOT NULL CHECK (key_version >= 1),
        schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
        nonce BLOB NOT NULL,
        ciphertext_blob BLOB NOT NULL,
        vector_hmac BLOB NOT NULL,
        payload_hmac BLOB NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

_VECTOR_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = ((1, _VECTOR_MIGRATION_V1_SQL),)


def _migration_checksum(statements: tuple[str, ...]) -> str:
    joined = "\n;\n".join(s.strip() for s in statements)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def build_vector_aad(
    *,
    schema_version: int,
    key_version: int,
    memory_id: str,
    model_id: str,
    dim: int,
) -> bytes:
    """Construct domain-separated AES-256-GCM AAD matching docs/V3_MEMORY_DESIGN.md."""
    return f"vec|v{schema_version}|kv{key_version}|{memory_id}|{model_id}|{dim}".encode()


def pack_float32(vector: Sequence[float], *, expected_dim: int) -> bytes:
    """Normalize and serialize a vector to little-endian float32 bytes."""
    normed = normalize_vector(vector, expected_dim=expected_dim)
    arr = array.array("f", normed)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tobytes()


def unpack_float32(raw: bytes, *, expected_dim: int) -> tuple[float, ...]:
    """Deserialize and validate little-endian float32 vector bytes."""
    expected_bytes = expected_dim * 4
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) != expected_bytes:
        raise MemoryValidationError(
            f"Vector byte length mismatch: expected {expected_bytes} bytes."
        )
    arr = array.array("f")
    arr.frombytes(bytes(raw))
    if sys.byteorder != "little":
        arr.byteswap()
    vec = tuple(float(x) for x in arr)
    if not all(math.isfinite(x) for x in vec):
        raise MemoryValidationError("Decoded vector contains non-finite values.")
    return vec


@dataclass(frozen=True, slots=True)
class VectorMatch:
    """Similarity search result containing ONLY identifier and score (no plaintext)."""

    memory_id: str
    score: float


class VectorIndex:
    """Thread-safe encrypted SQLite local vector index."""

    def __init__(
        self,
        db_path: Path,
        key_manager: KeyManager,
        *,
        provider_id: str = "sam_local_hashed_ngram",
        model_id: str = "hashed_ngram_v1",
        dim: int = 256,
    ) -> None:
        if not isinstance(model_id, str) or not model_id.strip():
            raise MemoryValidationError("model_id must be a non-empty string.")
        if isinstance(dim, bool) or not isinstance(dim, int) or dim < 16 or dim > 4096:
            raise MemoryValidationError("dim must be an integer in [16, 4096].")
        self.db_path = db_path
        self.key_manager = key_manager
        self.provider_id = provider_id
        self.model_id = model_id.strip()
        self.dim = dim
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self.last_skipped_corrupt: int = 0
        self.last_skipped_stale: int = 0

    @property
    def is_open(self) -> bool:
        """Return True when the SQLite vector-index connection is open."""
        return self._conn is not None

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise MemoryDatabaseError("VectorIndex is closed; call open() first.")
        return self._conn

    def _require_unlocked_keys(self) -> int:
        if not self.key_manager.is_unlocked:
            raise MemoryKeyError("KeyManager must be unlocked before accessing VectorIndex.")
        return self.key_manager.active_key_version

    def _validate_provider(self, model_id: str | None, dim: int | None) -> tuple[str, int]:
        m_id = self.model_id if model_id is None else model_id
        d = self.dim if dim is None else dim
        if m_id != self.model_id:
            raise MemoryValidationError(
                f"Model mismatch: got '{m_id}', expected '{self.model_id}'."
            )
        if d != self.dim:
            raise MemoryValidationError(f"Dimension mismatch: got {d}, expected {self.dim}.")
        return m_id, d

    def _validate_payload_hmac(self, payload_hmac: bytes) -> bytes:
        if not isinstance(payload_hmac, (bytes, bytearray, memoryview)) or len(payload_hmac) != 32:
            raise MemoryValidationError("payload_hmac must be 32 bytes.")
        return bytes(payload_hmac)

    def open(self) -> None:
        """Open vector index SQLite DB, verify integrity, configure WAL, and migrate."""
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
                    isolation_level=None,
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
                raise MemoryDatabaseError("Failed to open vector index database.") from exc

            try:
                if existed_before:
                    chk = conn.execute("PRAGMA integrity_check").fetchone()
                    if chk is None or chk[0] != "ok":
                        raise MemoryDatabaseError("Vector index SQLite integrity check failed.")
                self._apply_migrations(conn)
                self._check_or_store_meta(conn)
            except Exception:
                conn.close()
                raise

            self._conn = conn

    def _apply_migrations(self, conn: sqlite3.Connection) -> None:
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vector_schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL,
                    checksum TEXT NOT NULL
                )
                """
            )
            applied = {
                int(r["version"]): str(r["checksum"])
                for r in conn.execute("SELECT version, checksum FROM vector_schema_migrations")
            }
            for version, statements in _VECTOR_MIGRATIONS:
                cs = _migration_checksum(statements)
                if version in applied:
                    if applied[version] != cs:
                        raise MemoryDatabaseError(
                            f"Vector migration v{version} checksum mismatch."
                        )
                    continue
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO vector_schema_migrations (version, applied_at, checksum) "
                    "VALUES (?, ?, ?)",
                    (version, utc_now_iso(), cs),
                )
            conn.execute("COMMIT")
        except MemoryDatabaseError:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MemoryDatabaseError("Vector index migration failed and rolled back.") from exc

    def _check_or_store_meta(self, conn: sqlite3.Connection) -> None:
        rows = {
            str(r["meta_key"]): str(r["meta_value"])
            for r in conn.execute("SELECT meta_key, meta_value FROM vector_meta")
        }
        expected = {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "dim": str(self.dim),
        }
        for key, val in expected.items():
            if key in rows and rows[key] != val:
                raise MemoryValidationError(
                    f"Vector index incompatible metadata for '{key}': "
                    f"stored='{rows[key]}', expected='{val}'."
                )
        conn.execute("BEGIN IMMEDIATE")
        try:
            for key, val in expected.items():
                if key not in rows:
                    conn.execute(
                        "INSERT INTO vector_meta (meta_key, meta_value) VALUES (?, ?)",
                        (key, val),
                    )
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MemoryDatabaseError("Failed initializing vector metadata.") from exc

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    def __enter__(self) -> VectorIndex:
        self.open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _bump_generation(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT meta_value FROM vector_meta WHERE meta_key = 'generation_id'"
        ).fetchone()
        nxt = (int(row["meta_value"]) if row is not None else 0) + 1
        conn.execute(
            "INSERT INTO vector_meta (meta_key, meta_value) VALUES ('generation_id', ?) "
            "ON CONFLICT(meta_key) DO UPDATE SET meta_value = excluded.meta_value",
            (str(nxt),),
        )
        return nxt

    @property
    def generation_id(self) -> int:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT meta_value FROM vector_meta WHERE meta_key = 'generation_id'"
            ).fetchone()
            return int(row["meta_value"]) if row is not None else 0

    def _encrypt_entry(
        self,
        memory_id: str,
        vector: Sequence[float],
        *,
        key_version: int,
        model_id: str,
        dim: int,
    ) -> tuple[bytes, bytes, bytes]:
        packed = pack_float32(vector, expected_dim=dim)
        aad = build_vector_aad(
            schema_version=VECTOR_SCHEMA_VERSION,
            key_version=key_version,
            memory_id=memory_id,
            model_id=model_id,
            dim=dim,
        )
        encrypted = self.key_manager.encrypt_vector(packed, aad)
        vec_hmac = self.key_manager.compute_integrity_mac(packed)
        return encrypted.nonce, encrypted.ciphertext, vec_hmac

    def insert(
        self,
        memory_id: str,
        vector: Sequence[float],
        *,
        payload_hmac: bytes,
        model_id: str | None = None,
        dim: int | None = None,
    ) -> None:
        """Insert a new encrypted vector entry (fails if `memory_id` already exists)."""
        mid = validate_memory_id(memory_id)
        m_id, d = self._validate_provider(model_id, dim)
        p_hmac = self._validate_payload_hmac(payload_hmac)

        with self._lock:
            conn = self._require_conn()
            kv = self._require_unlocked_keys()
            nonce, ct, v_hmac = self._encrypt_entry(
                mid, vector, key_version=kv, model_id=m_id, dim=d
            )
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO vectors (
                        memory_id, model_id, dim, key_version, schema_version,
                        nonce, ciphertext_blob, vector_hmac, payload_hmac, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        m_id,
                        d,
                        kv,
                        VECTOR_SCHEMA_VERSION,
                        nonce,
                        ct,
                        v_hmac,
                        p_hmac,
                        utc_now_iso(),
                    ),
                )
                self._bump_generation(conn)
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError(f"Vector '{mid}' already exists.") from exc
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to insert vector entry.") from exc

    def update(
        self,
        memory_id: str,
        vector: Sequence[float],
        *,
        payload_hmac: bytes,
        model_id: str | None = None,
        dim: int | None = None,
    ) -> None:
        """Re-encrypt and update an existing vector entry with a fresh nonce."""
        mid = validate_memory_id(memory_id)
        m_id, d = self._validate_provider(model_id, dim)
        p_hmac = self._validate_payload_hmac(payload_hmac)

        with self._lock:
            conn = self._require_conn()
            kv = self._require_unlocked_keys()
            nonce, ct, v_hmac = self._encrypt_entry(
                mid, vector, key_version=kv, model_id=m_id, dim=d
            )
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    """
                    UPDATE vectors
                    SET model_id = ?, dim = ?, key_version = ?, schema_version = ?,
                        nonce = ?, ciphertext_blob = ?, vector_hmac = ?, payload_hmac = ?,
                        updated_at = ?
                    WHERE memory_id = ?
                    """,
                    (
                        m_id,
                        d,
                        kv,
                        VECTOR_SCHEMA_VERSION,
                        nonce,
                        ct,
                        v_hmac,
                        p_hmac,
                        utc_now_iso(),
                        mid,
                    ),
                )
                if cur.rowcount == 0:
                    conn.execute("ROLLBACK")
                    raise MemoryNotFoundError(f"Vector '{mid}' not found.")
                self._bump_generation(conn)
                conn.execute("COMMIT")
            except MemoryNotFoundError:
                raise
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to update vector entry.") from exc

    def upsert(
        self,
        memory_id: str,
        vector: Sequence[float],
        *,
        payload_hmac: bytes,
        model_id: str | None = None,
        dim: int | None = None,
    ) -> None:
        """Insert or update an encrypted vector entry atomically."""
        mid = validate_memory_id(memory_id)
        m_id, d = self._validate_provider(model_id, dim)
        p_hmac = self._validate_payload_hmac(payload_hmac)

        with self._lock:
            conn = self._require_conn()
            kv = self._require_unlocked_keys()
            nonce, ct, v_hmac = self._encrypt_entry(
                mid, vector, key_version=kv, model_id=m_id, dim=d
            )
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO vectors (
                        memory_id, model_id, dim, key_version, schema_version,
                        nonce, ciphertext_blob, vector_hmac, payload_hmac, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(memory_id) DO UPDATE SET
                        model_id = excluded.model_id,
                        dim = excluded.dim,
                        key_version = excluded.key_version,
                        schema_version = excluded.schema_version,
                        nonce = excluded.nonce,
                        ciphertext_blob = excluded.ciphertext_blob,
                        vector_hmac = excluded.vector_hmac,
                        payload_hmac = excluded.payload_hmac,
                        updated_at = excluded.updated_at
                    """,
                    (
                        mid,
                        m_id,
                        d,
                        kv,
                        VECTOR_SCHEMA_VERSION,
                        nonce,
                        ct,
                        v_hmac,
                        p_hmac,
                        utc_now_iso(),
                    ),
                )
                self._bump_generation(conn)
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to upsert vector entry.") from exc

    def _decrypt_row(self, row: sqlite3.Row) -> tuple[float, ...]:
        m_id = str(row["model_id"])
        d = int(row["dim"])
        if m_id != self.model_id or d != self.dim:
            raise MemoryValidationError("Stored vector metadata does not match active provider.")
        row_kv = int(row["key_version"])
        aad = build_vector_aad(
            schema_version=int(row["schema_version"]),
            key_version=row_kv,
            memory_id=str(row["memory_id"]),
            model_id=m_id,
            dim=d,
        )
        raw = self.key_manager.decrypt_vector_with_version(
            bytes(row["nonce"]),
            bytes(row["ciphertext_blob"]),
            aad,
            row_kv,
        )
        self.key_manager.require_integrity_mac_with_version(raw, bytes(row["vector_hmac"]), row_kv)
        return unpack_float32(raw, expected_dim=d)

    def get(
        self,
        memory_id: str,
        *,
        expected_payload_hmac: bytes | None = None,
    ) -> tuple[float, ...]:
        """Decrypt, authenticate, and return a vector entry (fail closed)."""
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            row = conn.execute("SELECT * FROM vectors WHERE memory_id = ?", (mid,)).fetchone()
            if row is None:
                raise MemoryNotFoundError(f"Vector '{mid}' not found.")
            if (
                expected_payload_hmac is not None
                and bytes(row["payload_hmac"]) != bytes(expected_payload_hmac)
            ):
                raise MemoryIntegrityError(
                    f"Vector '{mid}' payload_hmac mismatch (stale or mismatched entry)."
                )
            return self._decrypt_row(row)

    def delete(self, memory_id: str) -> bool:
        """Delete a vector entry, checkpoint WAL, and verify absence."""
        mid = validate_memory_id(memory_id)
        with self._lock:
            conn = self._require_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute("DELETE FROM vectors WHERE memory_id = ?", (mid,))
                if cur.rowcount > 0:
                    self._bump_generation(conn)
                conn.execute("COMMIT")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                check = conn.execute("SELECT 1 FROM vectors WHERE memory_id = ?", (mid,)).fetchone()
                return check is None and cur.rowcount > 0
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Failed to delete vector entry.") from exc

    def search(
        self,
        query_vector: Sequence[float],
        *,
        top_k: int = 10,
        min_score: float = 0.0,
        active_id_hmacs: dict[str, bytes] | None = None,
        model_id: str | None = None,
        dim: int | None = None,
    ) -> list[VectorMatch]:
        """Return deterministically ranked `(memory_id, score)` matches.

        When `active_id_hmacs` is supplied (from authoritative `MemoryDatabase`),
        any orphaned, deleted, pending_delete, or stale-HMAC vector is excluded.
        Corrupt/tampered vectors are skipped safely and counted in `last_skipped_corrupt`.
        """
        self._validate_provider(model_id, dim)
        if top_k < 1:
            return []
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
            raise MemoryValidationError("min_score must be a finite number.")
        if not math.isfinite(float(min_score)):
            raise MemoryValidationError("min_score must be finite.")
        q_vec = normalize_vector(validate_vector(query_vector, expected_dim=self.dim))

        skipped_corrupt = 0
        skipped_stale = 0
        matches: list[VectorMatch] = []

        with self._lock:
            conn = self._require_conn()
            self._require_unlocked_keys()
            rows = conn.execute("SELECT * FROM vectors").fetchall()
            for row in rows:
                mid = str(row["memory_id"])
                if active_id_hmacs is not None:
                    expected_hmac = active_id_hmacs.get(mid)
                    if expected_hmac is None or bytes(row["payload_hmac"]) != expected_hmac:
                        skipped_stale += 1
                        continue
                try:
                    vec = self._decrypt_row(row)
                except (MemoryDecryptionError, MemoryIntegrityError, MemoryValidationError):
                    skipped_corrupt += 1
                    continue
                score = cosine_similarity(q_vec, vec)
                if score >= float(min_score):
                    matches.append(VectorMatch(memory_id=mid, score=score))

            self.last_skipped_corrupt = skipped_corrupt
            self.last_skipped_stale = skipped_stale

        matches.sort(key=lambda m: (-m.score, m.memory_id))
        return matches[: int(top_k)]

    def list_id_hmac_pairs(self) -> dict[str, bytes]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute("SELECT memory_id, payload_hmac FROM vectors").fetchall()
            return {str(r["memory_id"]): bytes(r["payload_hmac"]) for r in rows}

    def distinct_key_versions(self) -> set[int]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute("SELECT DISTINCT key_version FROM vectors").fetchall()
            return {int(r["key_version"]) for r in rows}

    def reencrypt_all(
        self,
        new_key_version: int,
        *,
        payload_hmac_overrides: dict[str, bytes] | None = None,
    ) -> dict[str, Any]:
        """Atomically re-encrypt every vector row to `new_key_version`.

        Decrypts and authenticates each entry using its stored `key_version`,
        re-encrypts with the target VEK and a fresh 12-byte nonce, updates
        `vector_hmac` with the target IK, and updates `payload_hmac` from
        `payload_hmac_overrides` when supplied by a caller holding the rotated
        primary DB HMACs. Preserves `model_id`, `dim`, `memory_id`, and `updated_at`.
        """
        if (
            isinstance(new_key_version, bool)
            or not isinstance(new_key_version, int)
            or new_key_version < 1
        ):
            raise MemoryKeyError("new_key_version must be a positive integer.")

        validated_overrides: dict[str, bytes] = {}
        if payload_hmac_overrides is not None:
            for raw_id, raw_mac in payload_hmac_overrides.items():
                mid = validate_memory_id(raw_id)
                validated_overrides[mid] = self._validate_payload_hmac(raw_mac)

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
                    "SELECT memory_id, model_id, dim, key_version, schema_version, "
                    "nonce, ciphertext_blob, vector_hmac, payload_hmac FROM vectors"
                ).fetchall()

                for row in rows:
                    mid = str(row["memory_id"])
                    m_id = str(row["model_id"])
                    d = int(row["dim"])
                    if m_id != self.model_id or d != self.dim:
                        raise MemoryValidationError(
                            "Stored vector metadata does not match active provider."
                        )
                    old_kv = int(row["key_version"])
                    schema_version = int(row["schema_version"])

                    old_aad = build_vector_aad(
                        schema_version=schema_version,
                        key_version=old_kv,
                        memory_id=mid,
                        model_id=m_id,
                        dim=d,
                    )
                    packed = self.key_manager.decrypt_vector_with_version(
                        bytes(row["nonce"]),
                        bytes(row["ciphertext_blob"]),
                        old_aad,
                        old_kv,
                    )
                    self.key_manager.require_integrity_mac_with_version(
                        packed,
                        bytes(row["vector_hmac"]),
                        old_kv,
                    )
                    unpack_float32(packed, expected_dim=d)

                    new_aad = build_vector_aad(
                        schema_version=schema_version,
                        key_version=new_key_version,
                        memory_id=mid,
                        model_id=m_id,
                        dim=d,
                    )
                    encrypted = self.key_manager.encrypt_vector_with_version(
                        packed,
                        new_aad,
                        new_key_version,
                    )
                    new_vec_hmac = self.key_manager.compute_integrity_mac_with_version(
                        packed,
                        new_key_version,
                    )
                    new_payload_hmac = validated_overrides.get(mid, bytes(row["payload_hmac"]))

                    conn.execute(
                        "UPDATE vectors SET key_version = ?, nonce = ?, ciphertext_blob = ?, "
                        "vector_hmac = ?, payload_hmac = ? WHERE memory_id = ?",
                        (
                            new_key_version,
                            encrypted.nonce,
                            encrypted.ciphertext,
                            new_vec_hmac,
                            new_payload_hmac,
                            mid,
                        ),
                    )
                    count += 1

                new_gen = self._bump_generation(conn)
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MemoryDatabaseError("Vector re-encryption failed and rolled back.") from exc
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
                    "Vector re-encryption committed, but WAL checkpoint failed."
                ) from exc

            checkpoint_ok = checkpoint[0] == 0
            logger.info(
                "Vector index re-encrypted (count=%d, target_kv=%d, gen=%d, checkpoint_ok=%s).",
                count,
                new_key_version,
                new_gen,
                checkpoint_ok,
            )
            return {
                "reencrypted_count": count,
                "target_key_version": new_key_version,
                "generation_id": new_gen,
                "checkpoint": checkpoint,
                "checkpoint_ok": checkpoint_ok,
            }

    def checkpoint(self) -> tuple[int, int, int]:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            return (int(row[0]), int(row[1]), int(row[2]))

    def integrity_check(self) -> dict[str, Any]:
        with self._lock:
            conn = self._require_conn()
            messages = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
            return {
                "ok": messages == ["ok"],
                "integrity": messages,
                "generation_id": self.generation_id,
                "model_id": self.model_id,
                "dim": self.dim,
            }
