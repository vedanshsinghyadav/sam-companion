"""Crash-injection, recovery, and adversarial tests for SAM V3 M6 Stage D rotation."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from pathlib import Path

import pytest

from sam.memory.crypto import KeyManager
from sam.memory.database import MemoryDatabase
from sam.memory.embeddings import HashedNgramEmbedder
from sam.memory.errors import (
    MemoryConsentError,
    MemoryKeyError,
    MemoryRotationError,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload
from sam.memory.rotation import (
    JOURNAL_FILENAME,
    STAGE_KEY_STAGED,
    STAGE_PRIMARY_ROTATED,
    STAGE_PROMOTED,
    STAGE_VECTOR_STAGED,
    STAGE_VECTOR_SWAPPED,
    _prev_vector_path,
    _rotating_vector_path,
    recover_rotation,
    rotate_keys,
)
from sam.memory.vector_index import VectorIndex


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"R:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"R:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


class _SimulatedCrash(RuntimeError):
    """Sentinel exception representing abrupt process crash mid-rotation."""


def _open_stack(base: Path, *, dim: int = 64):
    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    if (base / KEY_ENVELOPE_FILENAME).exists():
        km.unlock()
    else:
        km.initialize_new()
    db = MemoryDatabase(base / PRIMARY_DB_FILENAME, km)
    db.open()
    vec = VectorIndex(base / VECTOR_DB_FILENAME, km, dim=dim)
    vec.open()
    return km, db, vec


def _seed_pair(db: MemoryDatabase, vec: VectorIndex, dim: int = 64) -> dict[str, str]:
    emb = HashedNgramEmbedder(dim=dim)
    items = {
        "mem_1": "ULTRA_ROT_SENTINEL_ONE python async",
        "mem_2": "ULTRA_ROT_SENTINEL_TWO hinglish dost",
    }
    for mid, text in items.items():
        rec = db.create(
            MemoryPayload(text=text),
            tier="long_term",
            user_approved=True,
            memory_id=mid,
        )
        vec.insert(mid, emb.embed(text), payload_hmac=rec.payload_hmac)
    return items


def test_full_coordinated_rotation_and_repeated_rotation_with_privacy(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base = tmp_path / "rot_ok"
    with caplog.at_level(logging.INFO, logger="sam.memory.rotation"):
        km, db, vec = _open_stack(base)
        items = _seed_pair(db, vec)
        res = rotate_keys(base, km, db, vec)
        assert res.from_key_version == 1
        assert res.to_key_version == 2
        assert res.primary_reencrypted == 2
        assert res.vector_reencrypted == 2
        assert res.dropped_key_versions == (1,)
        assert km.active_key_version == 2
        assert km.available_key_versions == (2,)
        assert db.distinct_key_versions() == {2}
        assert vec.distinct_key_versions() == {2}
        assert not (base / JOURNAL_FILENAME).exists()
        assert not _rotating_vector_path(base / VECTOR_DB_FILENAME).exists()
        assert not _prev_vector_path(base / VECTOR_DB_FILENAME).exists()

        # Payload HMAC correspondence across rotated DBs.
        p_pairs = db.list_id_hmac_pairs()
        v_pairs = vec.list_id_hmac_pairs()
        assert p_pairs == v_pairs

        # Privacy: no plaintext or memory IDs in rotation logs.
        assert "ULTRA_ROT_SENTINEL_ONE" not in caplog.text
        assert "mem_1" not in caplog.text

        # Repeated rotation 2 -> 3 works seamlessly.
        res2 = rotate_keys(base, km, db, vec)
        assert res2.from_key_version == 2
        assert res2.to_key_version == 3
        assert res2.dropped_key_versions == (2,)
        for mid, expected in items.items():
            assert db.get(mid).payload.text == expected
        vec.close()
        db.close()


@pytest.mark.parametrize(
    "crash_stage",
    [
        STAGE_KEY_STAGED,
        STAGE_PRIMARY_ROTATED,
        STAGE_VECTOR_STAGED,
        STAGE_VECTOR_SWAPPED,
        STAGE_PROMOTED,
    ],
)
def test_crash_at_every_stage_recovers_forward_idempotently(
    tmp_path: Path,
    crash_stage: str,
) -> None:
    base = tmp_path / f"crash_{crash_stage}"
    km, db, vec = _open_stack(base)
    items = _seed_pair(db, vec)

    def _boom(stage: str) -> None:
        if stage == crash_stage:
            raise _SimulatedCrash(f"crash at {stage}")

    with pytest.raises(_SimulatedCrash):
        rotate_keys(base, km, db, vec, crash_hook=_boom)
    vec.close()
    db.close()

    # Simulated restart: fresh KeyManager/DB/VectorIndex + reality-first recovery.
    km2, db2, vec2 = _open_stack(base)
    rec = recover_rotation(base, km2, db2, vec2)
    assert rec.action == "resumed_forward"
    assert rec.active_key_version == 2
    assert rec.dropped_key_versions == (1,)
    assert km2.available_key_versions == (2,)
    assert db2.distinct_key_versions() == {2}
    assert vec2.distinct_key_versions() == {2}
    assert db2.list_id_hmac_pairs() == vec2.list_id_hmac_pairs()
    for mid, expected in items.items():
        assert db2.get(mid).payload.text == expected
    assert not (base / JOURNAL_FILENAME).exists()

    # Second recovery call is strictly idempotent.
    rec2 = recover_rotation(base, km2, db2, vec2)
    assert rec2.action == "clean"
    assert rec2.active_key_version == 2
    vec2.close()
    db2.close()


def test_stale_missing_and_corrupt_journal_trusts_actual_db_state(tmp_path: Path) -> None:
    base = tmp_path / "stale_journal"
    km, db, vec = _open_stack(base)
    items = _seed_pair(db, vec)

    # Crash after PRIMARY_ROTATED, then DELETE journal and ensure recovery still works!
    def _crash_primary(stage: str) -> None:
        if stage == STAGE_PRIMARY_ROTATED:
            raise _SimulatedCrash("primary done")

    with pytest.raises(_SimulatedCrash):
        rotate_keys(base, km, db, vec, crash_hook=_crash_primary)
    (base / JOURNAL_FILENAME).unlink()
    vec.close()
    db.close()

    km2, db2, vec2 = _open_stack(base)
    rec = recover_rotation(base, km2, db2, vec2)
    assert rec.action == "resumed_forward"
    assert rec.active_key_version == 2
    assert db2.list_id_hmac_pairs() == vec2.list_id_hmac_pairs()
    for mid, expected in items.items():
        assert db2.get(mid).payload.text == expected

    # Corrupt advisory journal on a clean DB is removed without harming data.
    (base / JOURNAL_FILENAME).write_text("{corrupt-json", encoding="utf-8")
    rec_clean = recover_rotation(base, km2, db2, vec2)
    assert rec_clean.action == "clean"
    assert rec_clean.stale_journal_removed is True
    assert not (base / JOURNAL_FILENAME).exists()
    vec2.close()
    db2.close()


def test_mixed_versions_missing_dek_and_vector_ahead_fail_closed(tmp_path: Path) -> None:
    # 1) Mixed key versions in primary DB fail closed without discarding keys.
    base_mix = tmp_path / "mixed"
    km, db, vec = _open_stack(base_mix)
    db.create(MemoryPayload(text="v1 row"), memory_id="r1")
    km.stage_next_dek()
    km.promote_key_version(2)
    db.create(MemoryPayload(text="v2 row"), memory_id="r2")
    with pytest.raises(MemoryRotationError, match="mixed key versions"):
        recover_rotation(base_mix, km, db, vec)
    assert km.available_key_versions == (1, 2)
    vec.close()
    db.close()

    # 2) Vector ahead of primary (v2 vs v1) fails closed.
    base_ahead = tmp_path / "vec_ahead"
    km_a, db_a, vec_a = _open_stack(base_ahead)
    _seed_pair(db_a, vec_a)
    km_a.stage_next_dek()
    vec_a.reencrypt_all(2)
    with pytest.raises(MemoryRotationError, match="Ambiguous"):
        recover_rotation(base_ahead, km_a, db_a, vec_a)
    assert km_a.available_key_versions == (1, 2)
    vec_a.close()
    db_a.close()

    # 3) Missing required DEK fails closed.
    base_miss = tmp_path / "missing_dek"
    km_m, db_m, vec_m = _open_stack(base_miss)
    _seed_pair(db_m, vec_m)
    env_path = base_miss / KEY_ENVELOPE_FILENAME
    env = json.loads(env_path.read_text(encoding="utf-8"))
    km_m.stage_next_dek()
    db_m.reencrypt_all(2)
    # Restore old envelope containing only v1 while DB is on v2.
    env_path.write_text(json.dumps(env), encoding="utf-8")
    km_m2 = KeyManager(env_path, protector=_MockDPAPI())
    km_m2.unlock()
    with pytest.raises(MemoryKeyError, match="missing from envelope"):
        recover_rotation(base_miss, km_m2, db_m, vec_m)
    vec_m.close()
    db_m.close()


def test_windows_rename_failure_preserves_recovery_files_and_rolls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = tmp_path / "rename_fail"
    km, db, vec = _open_stack(base)
    _seed_pair(db, vec)

    orig_replace = os.replace

    def _fail_live_move(src: Path | str, dst: Path | str) -> None:
        if Path(src) == base / VECTOR_DB_FILENAME:
            raise OSError("simulated Windows file lock")
        orig_replace(src, dst)

    monkeypatch.setattr("sam.memory.rotation.os.replace", _fail_live_move)
    with pytest.raises(MemoryRotationError, match="file lock"):
        rotate_keys(base, km, db, vec)
    monkeypatch.undo()

    # Staged file, journal, and both DEKs must remain intact for recovery.
    assert _rotating_vector_path(base / VECTOR_DB_FILENAME).exists()
    assert (base / JOURNAL_FILENAME).exists()
    assert km.available_key_versions == (1, 2)

    # Recovery succeeds once lock is gone.
    rec = recover_rotation(base, km, db, vec)
    assert rec.action == "resumed_forward"
    assert rec.active_key_version == 2
    assert db.list_id_hmac_pairs() == vec.list_id_hmac_pairs()
    vec.close()
    db.close()


def test_manager_auto_recovers_on_open_and_incognito_blocks_rotate(tmp_path: Path) -> None:
    base = tmp_path / "mgr_rot"
    incog = MemoryManager(tmp_path / "incog_rot", incognito=True)
    with pytest.raises(MemoryConsentError):
        incog.rotate_keys()
    with pytest.raises(MemoryConsentError):
        incog.recover_rotation()

    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    with MemoryManager(
        base,
        key_manager=km,
        embedder=HashedNgramEmbedder(dim=64),
        allow_init=True,
        allow_short_term_persistence=True,
        vector_dim=64,
    ) as mgr:
        mgr.create(
            MemoryPayload(text="manager rotation note"),
            tier="long_term",
            user_approved=True,
        )
        rot = mgr.rotate_keys()
        assert rot.to_key_version == 2
        assert mgr.verify_consistency()["ok"] is True

        # Simulate interrupted stage left behind on disk, then reopen MemoryManager.
        mgr._key_manager.stage_next_dek()
        mgr._db.reencrypt_all(3)

    km2 = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    with MemoryManager(
        base,
        key_manager=km2,
        embedder=HashedNgramEmbedder(dim=64),
        allow_init=False,
        vector_dim=64,
    ) as mgr2:
        # Opening automatically ran recover_rotation() before serving requests!
        assert mgr2._key_manager.active_key_version == 3
        assert mgr2._key_manager.available_key_versions == (3,)
        assert mgr2.verify_consistency()["ok"] is True
        assert mgr2.list_active()[0].payload.text == "manager rotation note"
        # Ensure SQLite files remain healthy.
        conn = sqlite3.connect(str(base / PRIMARY_DB_FILENAME))
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        conn.close()
