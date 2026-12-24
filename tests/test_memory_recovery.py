"""Regression tests for restore and backup recovery (audit A-02, A-03, A-04, A-08)."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

import sam.memory.database as database_module
from sam.cli.main import main
from sam.memory.backup import (
    PREV_RESTORE_PREFIX,
    RESTORE_CONFIRMATION_PHRASE,
    RESTORE_JOURNAL_FILENAME,
    ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
    detect_interrupted_restore,
    restore_backup,
    verify_backup,
)
from sam.memory.crypto import KeyManager
from sam.memory.errors import MemoryBackupError, MemoryConsentError, MemoryKeyError
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload
from sam.memory.wipe import WIPE_LIVE_CONFIRMATION_PHRASE

PASSPHRASE = "RECOVERY_TEST_PASS"
LIVE_FILES = (PRIMARY_DB_FILENAME, VECTOR_DB_FILENAME, KEY_ENVELOPE_FILENAME)


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"T:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"T:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


class _Killed(BaseException):
    """Stands in for a process kill: `except Exception` cleanup must not see it."""


def _manager(base: Path, *, allow_init: bool = False) -> MemoryManager:
    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    return MemoryManager(base, key_manager=km, allow_init=allow_init)


def _texts(base: Path) -> set[str]:
    with _manager(base) as mgr:
        assert mgr.verify_consistency()["ok"] is True
        return {r.payload.text for r in mgr.list_active()}


def _remember(mgr: MemoryManager, text: str) -> None:
    mgr.create(MemoryPayload(text=text), tier="long_term", user_approved=True)


@pytest.fixture
def store(tmp_path: Path) -> tuple[Path, Path]:
    """A store holding 'old' and 'new', plus a backup taken when it held only 'old'."""
    base = tmp_path / "live"
    with _manager(base, allow_init=True) as mgr:
        _remember(mgr, "old")
        backup = mgr.create_backup(tmp_path / "backups", PASSPHRASE).backup_dir
        _remember(mgr, "new")
    return base, backup


def _restore(mgr: MemoryManager, backup: Path) -> None:
    mgr.restore_backup(backup, PASSPHRASE, confirmation=RESTORE_CONFIRMATION_PHRASE)


def _restore_with_hook(base: Path, backup: Path, stage: str, exc: type[BaseException]) -> None:
    mgr = _manager(base)

    def hook(reached: str) -> None:
        if reached == stage:
            raise exc(stage)

    try:
        restore_backup(
            base,
            backup,
            PASSPHRASE,
            confirmation=RESTORE_CONFIRMATION_PHRASE,
            key_manager=mgr._key_manager,
            db=mgr._db,
            vectors=mgr._vectors,
            crash_hook=hook,
        )
    finally:
        mgr._vectors.close()
        mgr._db.close()


@pytest.mark.parametrize("damaged", LIVE_FILES)
@pytest.mark.parametrize("damage", ["corrupt", "missing"])
def test_restore_works_when_live_store_is_damaged(
    store: tuple[Path, Path], damaged: str, damage: str
) -> None:
    base, backup = store
    if damage == "corrupt":
        (base / damaged).write_bytes(b"junk" * 3000)
    else:
        (base / damaged).unlink()
    mgr = _manager(base)
    if damage == "corrupt":
        with pytest.raises(Exception, match=r"(?i)corrupt|failed"):
            mgr.open()
    _restore(mgr, backup)
    assert [r.payload.text for r in mgr.list_active()] == ["old"]
    mgr.close()
    assert detect_interrupted_restore(base) == []
    assert _texts(base) == {"old"}


def test_restore_works_after_wipe(store: tuple[Path, Path]) -> None:
    base, backup = store
    with _manager(base) as mgr:
        mgr.wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE)
    with pytest.raises(MemoryKeyError):
        _manager(base).open()
    mgr = _manager(base)
    _restore(mgr, backup)
    mgr.close()
    assert _texts(base) == {"old"}


def test_locked_file_during_restore_leaves_store_usable(
    store: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, backup = store
    real_replace = os.replace
    for locked in LIVE_FILES:

        def replace(src: Path, dst: Path, locked: str = locked) -> None:
            if Path(src) == base / locked:
                raise PermissionError("simulated Windows lock")
            real_replace(src, dst)

        mgr = _manager(base)
        with monkeypatch.context() as patch:
            patch.setattr("sam.memory.backup.os.replace", replace)
            with pytest.raises(MemoryBackupError, match="rolled back"):
                _restore(mgr, backup)
        mgr.close()
        assert detect_interrupted_restore(base) == []
        assert _texts(base) == {"old", "new"}


def test_failure_while_staging_does_not_block_next_open(store: tuple[Path, Path]) -> None:
    base, backup = store
    with pytest.raises(OSError):
        _restore_with_hook(base, backup, "RESTORE_STAGED", OSError)
    assert detect_interrupted_restore(base) == []
    assert _texts(base) == {"old", "new"}


def test_kill_after_swap_needs_explicit_rollback(store: tuple[Path, Path]) -> None:
    base, backup = store
    with pytest.raises(_Killed):
        _restore_with_hook(base, backup, "RESTORE_SWAPPED", _Killed)
    with pytest.raises(MemoryBackupError, match="Interrupted restore"):
        _manager(base).open()
    with pytest.raises(MemoryBackupError, match="restore-rollback"):
        _restore(_manager(base), backup)
    with pytest.raises(MemoryConsentError):
        _manager(base).rollback_interrupted_restore(confirmation="yes")
    restored = _manager(base).rollback_interrupted_restore(
        confirmation=ROLLBACK_RESTORE_CONFIRMATION_PHRASE
    )
    assert restored == list(LIVE_FILES)
    assert _texts(base) == {"old", "new"}


def test_rollback_removes_files_that_did_not_exist_before(store: tuple[Path, Path]) -> None:
    base, backup = store
    (base / PRIMARY_DB_FILENAME).unlink()
    with pytest.raises(_Killed):
        _restore_with_hook(base, backup, "RESTORE_SWAPPED", _Killed)
    _manager(base).rollback_interrupted_restore(confirmation=ROLLBACK_RESTORE_CONFIRMATION_PHRASE)
    assert not (base / PRIMARY_DB_FILENAME).exists()
    assert detect_interrupted_restore(base) == []


@pytest.mark.parametrize("already_removed", range(4))
@pytest.mark.parametrize("has_journal", [True, False])
@pytest.mark.parametrize("via_rollback", [True, False])
def test_kill_during_final_cleanup_keeps_restored_data(
    store: tuple[Path, Path], already_removed: int, has_journal: bool, via_rollback: bool
) -> None:
    base, backup = store
    if not has_journal and already_removed == 0:
        pytest.skip("v0.3.0 state is indistinguishable from an unverified swap")
    with pytest.raises(_Killed):
        _restore_with_hook(base, backup, "RESTORE_COMMITTED", _Killed)
    for name in LIVE_FILES[:already_removed]:
        (base / f"{PREV_RESTORE_PREFIX}{name}").unlink()
    if not has_journal:  # v0.3.0 left no journal behind.
        (base / RESTORE_JOURNAL_FILENAME).unlink()
        shutil.rmtree(base / "restore_staging")
    if via_rollback:
        assert (
            _manager(base).rollback_interrupted_restore(
                confirmation=ROLLBACK_RESTORE_CONFIRMATION_PHRASE
            )
            == []
        )
    assert _texts(base) == {"old"}
    assert detect_interrupted_restore(base) == []


def test_rollback_keeps_rows_that_were_only_in_the_wal(store: tuple[Path, Path]) -> None:
    base, backup = store
    crashed = base.parent / "crashed"
    mgr = _manager(base)
    mgr.open()
    _remember(mgr, "only in wal")
    crashed.mkdir()
    for name in (*LIVE_FILES, f"{PRIMARY_DB_FILENAME}-wal", f"{VECTOR_DB_FILENAME}-wal"):
        shutil.copyfile(base / name, crashed / name)
    mgr.close()
    assert (crashed / f"{PRIMARY_DB_FILENAME}-wal").stat().st_size > 0

    with pytest.raises(MemoryBackupError, match="rolled back"):
        _restore_with_hook(crashed, backup, "RESTORE_SWAPPED", RuntimeError)
    assert _texts(crashed) == {"old", "new", "only in wal"}


def test_verify_never_changes_backup_even_across_schema_upgrade(
    store: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, backup = store

    def fingerprint() -> dict[str, str]:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in backup.iterdir()}

    before = fingerprint()
    with monkeypatch.context() as patch:
        patch.setattr(
            database_module,
            "_MIGRATIONS",
            (*database_module._MIGRATIONS, (2, ("CREATE TABLE future_table (x INTEGER)",))),
        )
        assert verify_backup(backup, PASSPHRASE).primary_schema_version == 1
        assert fingerprint() == before
        mgr = _manager(base)
        _restore(mgr, backup)
        assert mgr._db.schema_version() == 2
        mgr.close()
        assert _texts(base) == {"old"}
    assert fingerprint() == before
    assert verify_backup(backup, PASSPHRASE).ok


def test_cli_restore_rollback_requires_exact_phrase(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--root", str(tmp_path), "--json", "memory", "restore-rollback", "--confirm"]
    assert main([*args, "nope"]) == 1
    assert main([*args, ROLLBACK_RESTORE_CONFIRMATION_PHRASE]) == 0
    assert '"files_rolled_back": []' in capsys.readouterr().out
