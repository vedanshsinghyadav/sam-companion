"""Comprehensive adversarial & unit tests for SAM V3 M4 embeddings & vector index."""

from __future__ import annotations

import math
import sqlite3
import threading
from pathlib import Path

import pytest

from sam.memory.crypto import INFO_IK, KeyManager, compute_hmac, derive_subkey, generate_dek
from sam.memory.embeddings import (
    HashedNgramEmbedder,
    cosine_similarity,
    normalize_vector,
    validate_vector,
)
from sam.memory.errors import (
    MemoryDatabaseError,
    MemoryDecryptionError,
    MemoryIntegrityError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryValidationError,
)
from sam.memory.vector_index import VectorIndex, pack_float32


class _MockDPAPI:
    def protect(self, b: bytes) -> bytes:
        return b"V:" + b[::-1]

    def unprotect(self, b: bytes) -> bytes:
        assert b.startswith(b"V:")
        return b[2:][::-1]


def _make_km(tmp_path: Path) -> KeyManager:
    km = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    km.initialize_new()
    return km


def _hmac(tag: str) -> bytes:
    return compute_hmac(derive_subkey(generate_dek(), INFO_IK), tag.encode("utf-8"))


def test_embedder_deterministic_normalized_and_multilingual() -> None:
    emb = HashedNgramEmbedder(dim=256)
    assert emb.is_neural is False
    assert emb.model_id == "hashed_ngram_v1"

    v1 = emb.embed("Hello SAM, kaise ho aaj?")
    v2 = emb.embed("Hello SAM, kaise ho aaj?")
    assert v1 == v2
    assert len(v1) == 256
    assert abs(math.sqrt(sum(x * x for x in v1)) - 1.0) < 1e-5

    # Hindi Devanagari works offline without errors
    hi = emb.embed("नमस्ते सैम, आज मौसम अच्छा है")
    assert len(hi) == 256
    assert cosine_similarity(v1, emb.embed("hello sam kaise ho")) > cosine_similarity(v1, hi)

    with pytest.raises(MemoryValidationError):
        emb.embed("   ")
    with pytest.raises(MemoryValidationError):
        HashedNgramEmbedder(dim=4)


def test_vector_validation_rejects_nan_inf_empty_and_wrong_dim() -> None:
    with pytest.raises(MemoryValidationError):
        validate_vector([])
    with pytest.raises(MemoryValidationError):
        validate_vector([float("nan"), 1.0])
    with pytest.raises(MemoryValidationError):
        validate_vector([float("inf"), 1.0])
    with pytest.raises(MemoryValidationError):
        validate_vector([1.0, 2.0], expected_dim=3)
    with pytest.raises(MemoryValidationError):
        validate_vector([True, 1.0])  # type: ignore[list-item]
    assert normalize_vector([0.0, 0.0]) == (0.0, 0.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_vector_encrypt_roundtrip_update_nonce_and_no_plaintext_leak(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=64)
    db_path = tmp_path / "vector_index.sqlite"
    vec = emb.embed("python coding project sam companion")
    raw_f32 = pack_float32(vec, expected_dim=64)
    ph = _hmac("m1")

    with VectorIndex(db_path, km, model_id=emb.model_id, dim=64) as idx:
        idx.insert("m1", vec, payload_hmac=ph)
        # Duplicate insert rejected
        with pytest.raises(MemoryDatabaseError, match="already exists"):
            idx.insert("m1", vec, payload_hmac=ph)

        got = idx.get("m1", expected_payload_hmac=ph)
        assert cosine_similarity(got, vec) > 0.9999

        # Capture nonce before update
        n1 = idx._conn.execute("SELECT nonce FROM vectors WHERE memory_id='m1'").fetchone()[0]
        ph2 = _hmac("m1-v2")
        vec2 = emb.embed("updated cooking recipe masala chai")
        idx.update("m1", vec2, payload_hmac=ph2)
        n2 = idx._conn.execute("SELECT nonce FROM vectors WHERE memory_id='m1'").fetchone()[0]
        assert n1 != n2
        assert idx.generation_id == 2

        # Wrong payload_hmac rejected
        with pytest.raises(MemoryIntegrityError):
            idx.get("m1", expected_payload_hmac=ph)

        # Verify raw float32 bytes do not appear in active DB/WAL/SHM
        for f in tmp_path.glob("vector_index.sqlite*"):
            assert raw_f32 not in f.read_bytes()


def test_vector_tamper_aad_swap_and_hmac_tamper(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=32)
    db_path = tmp_path / "vector_index.sqlite"
    with VectorIndex(db_path, km, model_id=emb.model_id, dim=32) as idx:
        idx.insert("a", emb.embed("alpha topic"), payload_hmac=_hmac("a"))
        idx.insert("b", emb.embed("beta topic"), payload_hmac=_hmac("b"))

    conn = sqlite3.connect(str(db_path))
    row_a = conn.execute(
        "SELECT nonce, ciphertext_blob FROM vectors WHERE memory_id='a'"
    ).fetchone()
    # Swap ciphertext from 'a' into 'b' (AAD mismatch!)
    conn.execute(
        "UPDATE vectors SET nonce=?, ciphertext_blob=? WHERE memory_id='b'",
        (row_a[0], row_a[1]),
    )
    # Tamper vector_hmac on 'a'
    conn.execute("UPDATE vectors SET vector_hmac=? WHERE memory_id='a'", (b"\x00" * 32,))
    conn.commit()
    conn.close()

    with VectorIndex(db_path, km, model_id=emb.model_id, dim=32) as idx:
        with pytest.raises(MemoryDecryptionError):
            idx.get("b")
        with pytest.raises(MemoryIntegrityError):
            idx.get("a")
        # Search safely skips corrupt entries instead of crashing
        matches = idx.search(emb.embed("alpha topic"))
        assert matches == []
        assert idx.last_skipped_corrupt == 2


def test_search_excludes_orphans_stale_and_ranks_deterministically(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=64)
    ph_a, ph_b, ph_orphan, ph_stale = _hmac("a"), _hmac("b"), _hmac("orphan"), _hmac("stale")

    with VectorIndex(tmp_path / "vector_index.sqlite", km, model_id=emb.model_id, dim=64) as idx:
        idx.insert("b_tie", emb.embed("identical query text"), payload_hmac=ph_b)
        idx.insert("a_tie", emb.embed("identical query text"), payload_hmac=ph_a)
        idx.insert("orphan", emb.embed("identical query text"), payload_hmac=ph_orphan)
        idx.insert("stale", emb.embed("identical query text"), payload_hmac=ph_stale)

        active = {"a_tie": ph_a, "b_tie": ph_b, "stale": _hmac("new-version")}
        matches = idx.search(emb.embed("identical query text"), active_id_hmacs=active)
        # Tie broken deterministically by memory_id ascending; orphan & stale excluded!
        assert [m.memory_id for m in matches] == ["a_tie", "b_tie"]
        assert idx.last_skipped_stale == 2
        assert all(m.score > 0.999 for m in matches)


def test_provider_mismatch_corrupt_db_locked_key_and_delete(tmp_path: Path) -> None:
    locked = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    with pytest.raises(MemoryKeyError):
        VectorIndex(tmp_path / "v.sqlite", locked).open()

    km = _make_km(tmp_path)
    db_path = tmp_path / "vector_index.sqlite"
    emb = HashedNgramEmbedder(dim=64)
    with VectorIndex(db_path, km, model_id="hashed_ngram_v1", dim=64) as idx:
        idx.insert("x1", emb.embed("test item"), payload_hmac=_hmac("x1"))
        with pytest.raises(MemoryValidationError):
            idx.insert("x2", emb.embed("test"), payload_hmac=_hmac("x2"), model_id="other_model")
        with pytest.raises(MemoryValidationError):
            idx.insert("x2", [0.1] * 32, payload_hmac=_hmac("x2"))
        assert idx.delete("x1") is True
        with pytest.raises(MemoryNotFoundError):
            idx.get("x1")

    # Reopening with wrong dim or model fails closed
    with pytest.raises(MemoryValidationError):
        VectorIndex(db_path, km, model_id="hashed_ngram_v1", dim=128).open()

    # Corrupt DB fails closed
    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_bytes(b"NOT A SQLITE DB" * 40)
    with pytest.raises(MemoryDatabaseError):
        VectorIndex(corrupt, km).open()


def test_concurrent_vector_upserts_and_reopen_persistence(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=64)
    db_path = tmp_path / "vector_index.sqlite"
    errors: list[Exception] = []

    with VectorIndex(db_path, km, model_id=emb.model_id, dim=64) as idx:
        def worker(i: int) -> None:
            try:
                idx.upsert(f"m_{i}", emb.embed(f"memory topic {i}"), payload_hmac=_hmac(f"m_{i}"))
            except Exception as exc:
                errors.append(exc)

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert errors == []
        assert idx.generation_id == 12
        assert idx.integrity_check()["ok"] is True

    with VectorIndex(db_path, km, model_id=emb.model_id, dim=64) as idx2:
        assert len(idx2.list_id_hmac_pairs()) == 12
        assert idx2.distinct_key_versions() == {1}
        res = idx2.search(emb.embed("memory topic 7"), top_k=3)
        assert res[0].memory_id == "m_7"


def test_vector_mid_migration_sql_error_and_checksum_mismatch_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sam.memory.vector_index as vi_mod

    km = _make_km(tmp_path)
    broken_path = tmp_path / "vec_mig_fail.sqlite"
    broken_stmts = (
        "CREATE TABLE vec_partial (id INTEGER PRIMARY KEY)",
        "INVALID VECTOR SQL STATEMENT",
    )
    monkeypatch.setattr(vi_mod, "_VECTOR_MIGRATIONS", ((1, broken_stmts),))

    with pytest.raises(MemoryDatabaseError, match="rolled back"):
        VectorIndex(broken_path, km).open()

    conn = sqlite3.connect(str(broken_path))
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()
    assert "vec_partial" not in tables
    assert "vector_schema_migrations" not in tables

    monkeypatch.undo()
    valid_path = tmp_path / "vec_cs.sqlite"
    with VectorIndex(valid_path, km):
        pass
    conn2 = sqlite3.connect(str(valid_path))
    conn2.execute("UPDATE vector_schema_migrations SET checksum = 'tampered' WHERE version = 1")
    conn2.commit()
    conn2.close()
    with pytest.raises(MemoryDatabaseError, match="checksum mismatch"):
        VectorIndex(valid_path, km).open()


def test_vector_reencrypt_all_empty_and_invalid_target(tmp_path: Path) -> None:
    km = _make_km(tmp_path)
    with VectorIndex(tmp_path / "vec_empty.sqlite", km, dim=64) as idx:
        with pytest.raises(MemoryKeyError):
            idx.reencrypt_all(0)
        with pytest.raises(MemoryKeyError):
            idx.reencrypt_all(True)  # type: ignore[arg-type]
        with pytest.raises(MemoryKeyError, match="not available"):
            idx.reencrypt_all(2)
        with pytest.raises(MemoryValidationError):
            idx.reencrypt_all(1, payload_hmac_overrides={"v1": b"short"})

        assert km.stage_next_dek() == 2
        res = idx.reencrypt_all(2)
        assert res["reencrypted_count"] == 0
        assert res["target_key_version"] == 2
        assert res["generation_id"] == 1
        assert res["checkpoint_ok"] is True


def test_vector_reencrypt_all_mixed_versions_overrides_and_reopen(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=64)
    db_path = tmp_path / "vec_rot.sqlite"
    v1_vec = emb.embed("python async programming guide")
    v2_vec = emb.embed("hinglish dost coffee conversation")

    with caplog.at_level(logging.INFO, logger="sam.memory.vector_index"), VectorIndex(
        db_path, km, model_id=emb.model_id, dim=64
    ) as idx:
        idx.insert("m_alpha", v1_vec, payload_hmac=_hmac("alpha-v1"))
        # Add a second entry encrypted under v2 to test mixed source versions -> v3.
        assert km.stage_next_dek() == 2
        km.promote_key_version(2)
        idx.insert("m_beta", v2_vec, payload_hmac=_hmac("beta-v2"))
        assert idx.distinct_key_versions() == {1, 2}

        conn = sqlite3.connect(str(db_path))
        before = {
            r[0]: (bytes(r[1]), bytes(r[2]), bytes(r[3]), r[4])
            for r in conn.execute(
                "SELECT memory_id, nonce, ciphertext_blob, vector_hmac, updated_at FROM vectors"
            ).fetchall()
        }
        conn.close()

        gen_before = idx.generation_id
        assert km.stage_next_dek() == 3
        overrides = {"m_alpha": _hmac("alpha-v3"), "m_beta": _hmac("beta-v3")}
        res = idx.reencrypt_all(3, payload_hmac_overrides=overrides)
        assert res["reencrypted_count"] == 2
        assert res["target_key_version"] == 3
        assert res["generation_id"] == gen_before + 1
        assert res["checkpoint_ok"] is True
        assert idx.distinct_key_versions() == {3}

        conn2 = sqlite3.connect(str(db_path))
        after = {
            r[0]: (bytes(r[1]), bytes(r[2]), bytes(r[3]), r[4])
            for r in conn2.execute(
                "SELECT memory_id, nonce, ciphertext_blob, vector_hmac, updated_at FROM vectors"
            ).fetchall()
        }
        conn2.close()

        new_nonces = set()
        for mid in before:
            assert after[mid][0] != before[mid][0]
            assert after[mid][1] != before[mid][1]
            assert after[mid][2] != before[mid][2]
            assert after[mid][3] == before[mid][3]
            new_nonces.add(after[mid][0])
        assert len(new_nonces) == 2

        # Privacy check: logs contain counts only, never IDs or vectors.
        assert "m_alpha" not in caplog.text
        assert "m_beta" not in caplog.text

        # Reading before promote works via row key_version and new payload HMAC overrides.
        assert idx.get("m_alpha", expected_payload_hmac=overrides["m_alpha"]) == pytest.approx(
            v1_vec, abs=1e-6
        )
        assert idx.get("m_beta", expected_payload_hmac=overrides["m_beta"]) == pytest.approx(
            v2_vec, abs=1e-6
        )

        km.promote_key_version(3)
        km.finalize_key_version(3)

    km_reopen = KeyManager(tmp_path / "key.envelope", protector=_MockDPAPI())
    assert km_reopen.unlock() == 3
    with VectorIndex(db_path, km_reopen, model_id=emb.model_id, dim=64) as idx2:
        assert idx2.distinct_key_versions() == {3}
        hits = idx2.search(v1_vec, active_id_hmacs=overrides, top_k=2)
        assert hits[0].memory_id == "m_alpha"
        # Repeated rotation 3 -> 4 works cleanly.
        assert km_reopen.stage_next_dek() == 4
        res2 = idx2.reencrypt_all(4)
        assert res2["reencrypted_count"] == 2
        assert idx2.distinct_key_versions() == {4}


def test_vector_reencrypt_all_rollback_and_busy_reader_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    km = _make_km(tmp_path)
    emb = HashedNgramEmbedder(dim=64)
    db_path = tmp_path / "vec_rb.sqlite"
    with VectorIndex(db_path, km, model_id=emb.model_id, dim=64) as idx:
        idx.insert("v1", emb.embed("first vector entry"), payload_hmac=_hmac("v1"))
        idx.insert("v2", emb.embed("second vector entry"), payload_hmac=_hmac("v2"))
        gen_before = idx.generation_id
        assert km.stage_next_dek() == 2

        # 1) Mid-loop encryption failure -> complete rollback.
        orig_enc = km.encrypt_vector_with_version
        calls = {"n": 0}

        def _fail_second(pt: bytes, aad: bytes, kv: int):
            calls["n"] += 1
            if calls["n"] == 2:
                raise MemoryDatabaseError("simulated mid-vector failure")
            return orig_enc(pt, aad, kv)

        monkeypatch.setattr(km, "encrypt_vector_with_version", _fail_second)
        with pytest.raises(MemoryDatabaseError, match="mid-vector"):
            idx.reencrypt_all(2)
        monkeypatch.undo()
        assert idx.distinct_key_versions() == {1}
        assert idx.generation_id == gen_before

        # 2) Corrupted ciphertext -> complete rollback.
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "UPDATE vectors SET ciphertext_blob = ? WHERE memory_id = 'v2'",
            (b"\x00" * 32,),
        )
        conn.commit()
        conn.close()
        with pytest.raises(MemoryDecryptionError):
            idx.reencrypt_all(2)
        assert idx.distinct_key_versions() == {1}
        assert idx.generation_id == gen_before

        # 3) Repair v2, then hold open external reader to verify truthful checkpoint_ok=False.
        idx.upsert("v2", emb.embed("second vector entry"), payload_hmac=_hmac("v2"))
        reader = sqlite3.connect(str(db_path))
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM vectors").fetchone()
        try:
            res = idx.reencrypt_all(2)
            assert res["reencrypted_count"] == 2
            assert res["checkpoint_ok"] is False
            assert res["checkpoint"][0] == 1
        finally:
            reader.close()
