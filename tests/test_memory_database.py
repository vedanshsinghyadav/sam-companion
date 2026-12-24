"""Comprehensive tests for SAM V3 M3 encrypted SQLite primary memory store."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sam.memory.crypto import KeyManager
from sam.memory.database import MemoryDatabase
from sam.memory.errors import (
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryValidationError,
)
from sam.memory.models import MemoryPayload


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"M:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        assert protected.startswith(b"M:")
        return protected[2:][::-1]


def _make_km(tmp_path: Path) -> KeyManager:
    km = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    km.initialize_new()
    return km


def test_open_creates_wal_fk_migrations_and_no_plaintext_leak(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "memory.sqlite"
    sentinel_text = "UNIQUE_PLAINTEXT_SENTINEL_12345"
    sentinel_cat = "UNIQUE_CATEGORY_HEALTH_999"
    sentinel_tag = "UNIQUE_TAG_PRIVATE_888"

    with MemoryDatabase(db_path, km) as db:
        assert db.schema_version() == 1
        assert db.generation_id == 0
        rec = db.create(
            MemoryPayload(
                text=sentinel_text,
                category=sentinel_cat,
                summary="UNIQUE_SUMMARY_777",
                tags=(sentinel_tag,),
                source="user_note",
            ),
            tier="long_term",
            user_approved=True,
            importance=0.9,
        )
        assert db.generation_id == 1
        fetched = db.get(rec.memory_id)
        assert fetched.payload.text == sentinel_text
        assert fetched.payload.category == sentinel_cat
        assert fetched.payload.tags == (sentinel_tag,)
        assert db.integrity_check()["ok"] is True
        db.checkpoint()

    # Raw SQLite file bytes must NEVER contain plaintext text, category, summary, or tags.
    raw_bytes = db_path.read_bytes()
    for sentinel in (
        sentinel_text.encode(),
        sentinel_cat.encode(),
        b"UNIQUE_SUMMARY_777",
        sentinel_tag.encode(),
        b"user_note",
    ):
        assert sentinel not in raw_bytes


def test_requires_unlocked_key_manager_and_consent_for_long_term(tmp_path: Path) -> None:
    locked_km = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    db = MemoryDatabase(tmp_path / "memory.sqlite", locked_km)
    with pytest.raises(MemoryKeyError):
        db.open()

    km = _make_km(tmp_path)
    with (
        MemoryDatabase(tmp_path / "memory.sqlite", km) as db2,
        pytest.raises(MemoryConsentError),
    ):
        db2.create(MemoryPayload(text="permanent fact"), tier="long_term", user_approved=False)


def test_secret_like_material_rejected_before_storage(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    fake_token = "ghp_" + "A" * 24
    with (
        MemoryDatabase(tmp_path / "memory.sqlite", km) as db,
        pytest.raises(MemoryValidationError, match="secret-like"),
    ):
        db.create(MemoryPayload(text=f"my token is {fake_token}"))


def test_update_mark_pending_delete_and_hard_delete_cascade(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    with MemoryDatabase(tmp_path / "memory.sqlite", km) as db:
        a = db.create(MemoryPayload(text="first"), tier="long_term", user_approved=True)
        b = db.create(MemoryPayload(text="second"), tier="long_term", user_approved=True)
        db.add_relation(a.memory_id, b.memory_id, "relates_to")
        assert len(db.get_relations(a.memory_id)) == 1

        updated = db.update(a.memory_id, MemoryPayload(text="first updated"), importance=0.8)
        assert updated.payload.text == "first updated"
        assert updated.payload_hmac != a.payload_hmac
        assert db.generation_id == 4

        # Phase 1: pending_delete hides record immediately
        assert db.mark_pending_delete(a.memory_id) is True
        assert db.pending_delete_ids() == [a.memory_id]
        with pytest.raises(MemoryNotFoundError):
            db.get(a.memory_id)
        assert [r.memory_id for r in db.list_active()] == [b.memory_id]

        # Phase 2: hard delete cascades relation and removes row
        assert db.hard_delete(a.memory_id) is True
        assert db.pending_delete_ids() == []
        assert db.get_relations(b.memory_id) == []


def test_ciphertext_tamper_aad_swap_and_hmac_tamper_fail_closed(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "memory.sqlite"
    with MemoryDatabase(db_path, km) as db:
        m1 = db.create(MemoryPayload(text="alpha"), tier="long_term", user_approved=True)
        m2 = db.create(MemoryPayload(text="beta"), tier="long_term", user_approved=True)

    # Swap ciphertext from m1 into m2 (AAD binding must catch it!)
    conn = sqlite3.connect(str(db_path))
    row1 = conn.execute(
        "SELECT payload_nonce, payload_ciphertext FROM memories WHERE memory_id = ?",
        (m1.memory_id,),
    ).fetchone()
    conn.execute(
        "UPDATE memories SET payload_nonce = ?, payload_ciphertext = ? WHERE memory_id = ?",
        (row1[0], row1[1], m2.memory_id),
    )
    # Tamper HMAC on m1 (HMAC check must catch it even though ciphertext is valid!)
    conn.execute(
        "UPDATE memories SET payload_hmac = ? WHERE memory_id = ?",
        (b"\x00" * 32, m1.memory_id),
    )
    conn.commit()
    conn.close()

    with MemoryDatabase(db_path, km) as db:
        with pytest.raises(MemoryDecryptionError):
            db.get(m2.memory_id)
        with pytest.raises(MemoryIntegrityError):
            db.get(m1.memory_id)
        events = db.audit_events()
        assert any(e["error_code"] == "mem_decrypt_failed" for e in events)
        # Audit table must never contain plaintext
        assert "alpha" not in str(events)
        assert "beta" not in str(events)


def test_corrupt_sqlite_file_fails_closed(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "corrupt.sqlite"
    db_path.write_bytes(b"THIS IS NOT A VALID SQLITE DATABASE" * 50)
    db = MemoryDatabase(db_path, km)
    with pytest.raises(MemoryDatabaseError):
        db.open()


def test_migration_checksum_mismatch_fails_closed(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "memory.sqlite"
    with MemoryDatabase(db_path, km):
        pass
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE schema_migrations SET checksum = 'tampered' WHERE version = 1")
    conn.commit()
    conn.close()
    with pytest.raises(MemoryDatabaseError, match="checksum mismatch"):
        MemoryDatabase(db_path, km).open()


def test_reencrypt_all_empty_db_and_invalid_target(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "empty_rot.sqlite"
    with MemoryDatabase(db_path, km) as db:
        with pytest.raises(MemoryKeyError):
            db.reencrypt_all(0)
        with pytest.raises(MemoryKeyError):
            db.reencrypt_all(True)  # type: ignore[arg-type]
        with pytest.raises(MemoryKeyError, match="not available"):
            db.reencrypt_all(2)

        assert km.stage_next_dek() == 2
        res = db.reencrypt_all(2)
        assert res["reencrypted_count"] == 0
        assert res["target_key_version"] == 2
        assert res["generation_id"] == 1
        assert res["checkpoint_ok"] is True
        assert db.audit_events(limit=1)[0]["action"] == "reencrypt_all"


def test_reencrypt_all_multiple_records_fresh_nonces_and_reopen(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "rot_multi.sqlite"
    sentinel_a = "ROTATION_SENTINEL_ALPHA_42"
    sentinel_b = "ROTATION_SENTINEL_BETA_84"
    with MemoryDatabase(db_path, km) as db:
        r1 = db.create(MemoryPayload(text=sentinel_a, category="work"), tier="long_term",
                       user_approved=True)
        r2 = db.create(MemoryPayload(text=sentinel_b, tags=("hindi",)), tier="short_term")
        r3 = db.create(MemoryPayload(text="pending delete row"), tier="short_term")
        db.mark_pending_delete(r3.memory_id)

        conn = sqlite3.connect(str(db_path))
        before = {
            row[0]: (bytes(row[1]), bytes(row[2]), bytes(row[3]), row[4])
            for row in conn.execute(
                "SELECT memory_id, payload_nonce, payload_ciphertext, payload_hmac, updated_at "
                "FROM memories"
            ).fetchall()
        }
        conn.close()

        gen_before = db.generation_id
        assert db.distinct_key_versions() == {1}

        assert km.stage_next_dek() == 2
        res = db.reencrypt_all(2)
        assert res["reencrypted_count"] == 3
        assert res["target_key_version"] == 2
        assert res["generation_id"] == gen_before + 1
        assert res["checkpoint_ok"] is True
        assert db.distinct_key_versions() == {2}

        conn2 = sqlite3.connect(str(db_path))
        after = {
            row[0]: (bytes(row[1]), bytes(row[2]), bytes(row[3]), row[4])
            for row in conn2.execute(
                "SELECT memory_id, payload_nonce, payload_ciphertext, payload_hmac, updated_at "
                "FROM memories"
            ).fetchall()
        }
        conn2.close()

        # Every row gets a fresh nonce, new ciphertext, new HMAC, and unchanged updated_at.
        new_nonces = set()
        for mid in before:
            assert after[mid][0] != before[mid][0]
            assert after[mid][1] != before[mid][1]
            assert after[mid][2] != before[mid][2]
            assert after[mid][3] == before[mid][3]
            new_nonces.add(after[mid][0])
        assert len(new_nonces) == 3

        # Reading before promote works via stored row key_version.
        assert db.get(r1.memory_id).payload.text == sentinel_a
        assert db.get(r2.memory_id).payload.text == sentinel_b
        assert db.get(r3.memory_id, include_pending_delete=True).key_version == 2

        # Audit events must not leak plaintext.
        audit_str = str(db.audit_events())
        assert sentinel_a not in audit_str
        assert sentinel_b not in audit_str
        assert any(e["action"] == "reencrypt_all" and e["outcome"] == "ok"
                   for e in db.audit_events())

        # Promote and finalize to v2, then reopen fresh.
        km.promote_key_version(2)
        km.finalize_key_version(2)

    km_reopen = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    assert km_reopen.unlock() == 2
    assert km_reopen.available_key_versions == (2,)
    with MemoryDatabase(db_path, km_reopen) as db2:
        assert db2.distinct_key_versions() == {2}
        assert db2.get(r1.memory_id).payload.text == sentinel_a
        assert db2.get(r2.memory_id).payload.text == sentinel_b
        # Repeated rotation 2 -> 3 works cleanly.
        assert km_reopen.stage_next_dek() == 3
        res2 = db2.reencrypt_all(3)
        assert res2["reencrypted_count"] == 3
        assert db2.distinct_key_versions() == {3}


def test_reencrypt_all_rolls_back_on_corrupt_row_and_mid_encryption_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "rot_rollback.sqlite"
    with MemoryDatabase(db_path, km) as db:
        r1 = db.create(MemoryPayload(text="row one safe"))
        r2 = db.create(MemoryPayload(text="row two safe"))
        gen_before = db.generation_id
        assert km.stage_next_dek() == 2

        # 1) Inject mid-rotation encryption failure on 2nd row.
        orig_encrypt = km.encrypt_content_with_version
        calls = {"n": 0}

        def _fail_second(pt: bytes, aad: bytes, kv: int):
            calls["n"] += 1
            if calls["n"] == 2:
                raise MemoryDatabaseError("simulated mid-rotation failure")
            return orig_encrypt(pt, aad, kv)

        monkeypatch.setattr(km, "encrypt_content_with_version", _fail_second)
        with pytest.raises(MemoryDatabaseError, match="mid-rotation"):
            db.reencrypt_all(2)
        monkeypatch.undo()

        # Verify zero partial commits: both rows remain on v1 and generation unchanged.
        assert db.distinct_key_versions() == {1}
        assert db.generation_id == gen_before
        assert db.get(r1.memory_id).payload.text == "row one safe"
        assert db.get(r2.memory_id).payload.text == "row two safe"

        # 2) Corrupt ciphertext on r2 -> reencrypt_all must fail closed & roll back.
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "UPDATE memories SET payload_ciphertext = ? WHERE memory_id = ?",
            (b"\x00" * 40, r2.memory_id),
        )
        conn.commit()
        conn.close()

        with pytest.raises(MemoryDecryptionError):
            db.reencrypt_all(2)
        assert db.distinct_key_versions() == {1}
        assert db.generation_id == gen_before
        assert db.get(r1.memory_id).payload.text == "row one safe"


def test_reencrypt_all_busy_reader_reports_checkpoint_false(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    db_path = tmp_path / "rot_busy.sqlite"
    with MemoryDatabase(db_path, km) as db:
        db.create(MemoryPayload(text="row held by reader"))
        assert km.stage_next_dek() == 2
        reader = sqlite3.connect(str(db_path))
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM memories").fetchone()
        try:
            res = db.reencrypt_all(2)
            assert res["reencrypted_count"] == 1
            assert res["checkpoint_ok"] is False
            assert res["checkpoint"][0] == 1
        finally:
            reader.close()


def test_sql_injection_and_invalid_id_blocked(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    with MemoryDatabase(tmp_path / "memory.sqlite", km) as db:
        db.create(MemoryPayload(text="safe row"))
        with pytest.raises(MemoryValidationError):
            db.get("1' OR '1'='1")
        with pytest.raises(MemoryValidationError):
            db.create(MemoryPayload(text="x"), memory_id="../escape")
        # Payload containing SQL keywords is stored harmlessly via parameterized queries
        rec = db.create(MemoryPayload(text="DROP TABLE memories; --"))
        assert db.get(rec.memory_id).payload.text == "DROP TABLE memories; --"
        assert db.integrity_check()["ok"] is True


def test_purge_expired_and_metadata_and_concurrent_writes(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    past = (datetime.now(tz=UTC) - timedelta(hours=2)).isoformat()
    future = (datetime.now(tz=UTC) + timedelta(hours=2)).isoformat()

    with MemoryDatabase(tmp_path / "memory.sqlite", km) as db:
        db.create(MemoryPayload(text="expired note"), tier="short_term", expires_at=past)
        keep = db.create(MemoryPayload(text="fresh note"), tier="short_term", expires_at=future)
        purged = db.purge_expired()
        assert len(purged) == 1
        assert [m.memory_id for m in db.list_metadata()] == [keep.memory_id]
        assert db.distinct_key_versions() == {1}

        # Concurrent multi-threaded writes stay consistent
        errors: list[Exception] = []

        def writer(idx: int) -> None:
            try:
                db.create(MemoryPayload(text=f"concurrent note {idx}"))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        assert len(db.list_active(limit=50)) == 11
        assert len(db.list_id_hmac_pairs()) == 11
        assert db.integrity_check()["ok"] is True


def test_mid_migration_sql_error_rolls_back_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sam.memory.database as db_mod

    km = _make_km(tmp_path)
    db_path = tmp_path / "mig_fail.sqlite"
    broken_stmts = (
        "CREATE TABLE partial_ok (id INTEGER PRIMARY KEY)",
        "THIS IS INVALID SQL SYNTAX",
    )
    monkeypatch.setattr(db_mod, "_MIGRATIONS", ((1, broken_stmts),))

    with pytest.raises(MemoryDatabaseError, match="rolled back"):
        MemoryDatabase(db_path, km).open()

    conn = sqlite3.connect(str(db_path))
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()
    # Transaction rollback ensures neither partial_ok nor schema_migrations persisted.
    assert "partial_ok" not in tables
    assert "schema_migrations" not in tables
