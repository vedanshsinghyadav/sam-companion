"""Regression tests for expiry (A-10), search index recovery (A-11), and damaged records (A-12)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import sam.memory.database as database_module
from sam.cli.main import main
from sam.memory.crypto import KeyManager
from sam.memory.errors import (
    MemoryDatabaseError,
    MemoryKeyError,
    MemoryNotFoundError,
    MemoryRotationError,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload

PASSPHRASE = "RESILIENCE_TEST_PASS"


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"T:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"T:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


def _manager(base: Path, *, dim: int = 256) -> MemoryManager:
    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    return MemoryManager(
        base,
        key_manager=km,
        allow_init=not (base / KEY_ENVELOPE_FILENAME).exists(),
        allow_short_term_persistence=True,
        vector_dim=dim,
    )


def _add(mgr: MemoryManager, text: str, *, tier: str = "long_term", **kwargs: object) -> str:
    payload = MemoryPayload(text=text)
    res = mgr.create(payload, tier=tier, user_approved=True, **kwargs)  # type: ignore[arg-type]
    return res.record.memory_id


def _texts(mgr: MemoryManager) -> set[str]:
    return {r.payload.text for r in mgr.list_active()}


def _sql(path: Path, statement: str, *args: object) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            assert conn.execute(statement, args).rowcount > 0
    finally:
        conn.close()


def _expire(base: Path, memory_id: str) -> None:
    past = (datetime.now(tz=UTC) - timedelta(minutes=1)).isoformat()
    _sql(
        base / PRIMARY_DB_FILENAME,
        "UPDATE memories SET expires_at = ? WHERE memory_id = ?",
        past,
        memory_id,
    )


def _damage(base: Path, memory_id: str) -> None:
    _sql(
        base / PRIMARY_DB_FILENAME,
        "UPDATE memories SET payload_ciphertext = zeroblob(64) WHERE memory_id = ?",
        memory_id,
    )


@pytest.fixture()
def base(tmp_path: Path) -> Path:
    return tmp_path / "memory"


@pytest.fixture()
def damaged(base: Path) -> tuple[Path, str]:
    """A store with two healthy memories and one damaged one."""
    with _manager(base) as mgr:
        _add(mgr, "green tea")
        bad = _add(mgr, "black tea")
        _add(mgr, "masala tea")
    _damage(base, bad)
    return base, bad


# A-10: expiry


def test_short_term_expires_after_a_day_by_default(base: Path) -> None:
    with _manager(base) as mgr:
        rec = mgr.get(_add(mgr, "note", tier="short_term"))
        assert rec.expires_at is not None
        left = datetime.fromisoformat(rec.expires_at) - datetime.now(tz=UTC)
        assert timedelta(hours=23, minutes=55) < left <= timedelta(hours=24)


def test_only_unkept_short_term_memories_get_an_expiry(base: Path) -> None:
    chosen = (datetime.now(tz=UTC) + timedelta(days=9)).isoformat()
    with _manager(base) as mgr:
        assert mgr.get(_add(mgr, "a")).expires_at is None
        kept = _add(mgr, "b", tier="short_term", retention_policy="keep")
        assert mgr.get(kept).expires_at is None
        own = mgr.get(_add(mgr, "c", tier="short_term", expires_at=chosen)).expires_at
        assert own is not None
        assert datetime.fromisoformat(own) == datetime.fromisoformat(chosen)


@pytest.mark.parametrize("access", ["get", "list", "search", "update", "export"])
def test_expired_memory_is_never_returned(base: Path, tmp_path: Path, access: str) -> None:
    with _manager(base) as mgr:
        gone = _add(mgr, "expired tea", tier="short_term")
        _add(mgr, "kept tea")
    _expire(base, gone)
    with _manager(base) as mgr:
        if access == "get":
            with pytest.raises(MemoryNotFoundError):
                mgr.get(gone)
        elif access == "update":
            with pytest.raises(MemoryNotFoundError):
                mgr.update(gone, MemoryPayload(text="revived"))
        elif access == "list":
            assert _texts(mgr) == {"kept tea"}
        elif access == "search":
            assert {r.record.payload.text for r in mgr.search("tea")} == {"kept tea"}
        else:
            mgr.export_memories(tmp_path / "out.json", confirm_plaintext=True)
            assert "expired tea" not in (tmp_path / "out.json").read_text(encoding="utf-8")
        assert gone not in mgr._db.list_id_hmac_pairs()
        assert gone not in mgr._vectors.list_id_hmac_pairs()


def test_session_memories_end_with_their_own_session(base: Path) -> None:
    with _manager(base) as other:
        theirs = _add(other, "theirs", tier="short_term", retention_policy="session")
        with _manager(base) as mgr:
            _add(mgr, "mine", tier="short_term", retention_policy="session")
            _add(mgr, "normal", tier="short_term")
            assert _texts(mgr) == {"theirs", "mine", "normal"}
        assert _texts(other) == {"theirs", "normal"}
        assert other.get(theirs).expires_at is not None  # Backstop if this process crashes.
    with _manager(base) as mgr:
        assert _texts(mgr) == {"normal"}


def test_changing_retention_changes_expiry(base: Path) -> None:
    with _manager(base) as mgr:
        mid = _add(mgr, "note", tier="short_term")
        before = mgr.get(mid).expires_at
        assert mgr.update(mid, MemoryPayload(text="edited")).record.expires_at == before
        kept = mgr.update(mid, MemoryPayload(text="kept"), retention_policy="keep")
        assert kept.record.expires_at is None
        again = mgr.update(mid, MemoryPayload(text="again"), retention_policy="ttl")
        assert again.record.expires_at is not None


# A-11: search index


@pytest.mark.parametrize("problem", ["junk", "truncated", "missing", "dimension"])
def test_unusable_index_is_rebuilt(base: Path, problem: str) -> None:
    with _manager(base) as mgr:
        _add(mgr, "green tea")
        _add(mgr, "train ticket")
    index = base / VECTOR_DB_FILENAME
    if problem == "junk":
        index.write_bytes(b"junk" * 3000)
    elif problem == "truncated":
        index.write_bytes(index.read_bytes()[:5000])
    elif problem == "missing":
        index.unlink()
    with _manager(base, dim=64 if problem == "dimension" else 256) as mgr:
        assert _texts(mgr) == {"green tea", "train ticket"}
        best = mgr.search("green tea")[0]
        assert best.record.payload.text == "green tea"
        assert best.vector_score > 0
        assert mgr.verify_consistency()["ok"]


def test_index_in_use_elsewhere_is_not_replaced(base: Path) -> None:
    with _manager(base) as mgr:
        _add(mgr, "green tea")
        with pytest.raises(MemoryDatabaseError, match="another process"):
            _manager(base, dim=64).open()
        assert mgr.search("green tea")[0].vector_score > 0
        assert mgr.verify_consistency()["ok"]


def test_damaged_primary_database_is_still_refused(base: Path) -> None:
    with _manager(base) as mgr:
        _add(mgr, "green tea")
    primary = base / PRIMARY_DB_FILENAME
    primary.write_bytes(b"junk" * 3000)
    with pytest.raises(MemoryDatabaseError):
        _manager(base).open()
    assert primary.read_bytes() == b"junk" * 3000


# A-12: damaged records


def test_damaged_record_does_not_hide_the_others(
    damaged: tuple[Path, str], tmp_path: Path
) -> None:
    base, bad = damaged
    with _manager(base) as mgr:
        assert _texts(mgr) == {"green tea", "masala tea"}
        assert mgr.last_unreadable_ids == (bad,)
        assert {r.record.payload.text for r in mgr.search("tea")} == {"green tea", "masala tea"}
        assert mgr.last_unreadable_ids == (bad,)
        out = mgr.export_memories(tmp_path / "out.json", confirm_plaintext=True)
        assert (out["complete"], out["record_count"]) == (False, 2)
        assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))[
            "unreadable_memory_ids"
        ] == [bad]


def test_damaged_record_is_reported_and_kept(damaged: tuple[Path, str]) -> None:
    base, bad = damaged
    with _manager(base) as mgr:
        assert mgr.reconcile().unreadable_records == 1
        assert mgr.rebuild_index() == 2
        assert not mgr.verify_consistency()["ok"]
        assert mgr.inspect_status(verify=True)["verification"]["unreadable_record_count"] == 1
        assert bad in mgr._db.list_id_hmac_pairs()  # Never deleted without being asked.


def test_rotation_refuses_until_damaged_record_is_deleted(damaged: tuple[Path, str]) -> None:
    base, bad = damaged
    with _manager(base) as mgr:
        with pytest.raises(MemoryRotationError, match=bad):
            mgr.rotate_keys()
        assert _texts(mgr) == {"green tea", "masala tea"}
        assert mgr.delete(bad).status == "deleted"
        mgr.rotate_keys()
        assert mgr.verify_consistency()["ok"]


def test_incomplete_backup_reports_and_prunes_nothing(
    base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sam.memory.backup as backup_module

    monkeypatch.setitem(backup_module.create_backup.__kwdefaults__, "scrypt_n", 2**14)
    backups = tmp_path / "backups"
    with _manager(base) as mgr:
        good = _add(mgr, "green tea")
        bad = _add(mgr, "black tea")
        mgr._db.add_relation(good, bad, "relates_to")
        first = mgr.create_backup(backups, PASSPHRASE, retain=1)
    _damage(base, bad)
    with _manager(base) as mgr:
        second = mgr.create_backup(backups, PASSPHRASE, retain=1)
        assert second.skipped_unreadable_ids == (bad,)
        assert second.pruned_backup_ids == ()
        assert first.backup_dir.is_dir()
        assert mgr.verify_backup(first.backup_dir, PASSPHRASE)
        assert mgr.verify_backup(second.backup_dir, PASSPHRASE)


def test_list_active_in_database_stays_strict(damaged: tuple[Path, str]) -> None:
    base, _ = damaged
    with _manager(base) as mgr, pytest.raises(database_module.UNREADABLE_RECORD_ERRORS):
        mgr._db.list_active()


def test_cli_warns_about_damaged_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = ["--root", str(tmp_path), "--json", "memory"]
    assert main([*root, "init"]) == 0
    base = tmp_path / "data" / "memory"
    with MemoryManager(base) as mgr:
        _add(mgr, "green tea")
        bad = _add(mgr, "black tea")
    _damage(base, bad)
    capsys.readouterr()
    assert main([*root, "list", "--show-text"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["unreadable_memory_ids"] == [bad]
    assert "damaged" in captured.err
    assert main([*root, "reconcile"]) == 1
