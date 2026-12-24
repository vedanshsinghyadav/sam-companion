"""Regression tests for restore and backup recovery (audit A-02 to A-04, A-08, A-09, A-17, A-18)."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path

import pytest

import sam.memory.database as database_module
from sam.cli.main import main
from sam.cli.memory_cli import _read_passphrase
from sam.memory.backup import (
    PREV_RESTORE_PREFIX,
    RESTORE_CONFIRMATION_PHRASE,
    RESTORE_JOURNAL_FILENAME,
    ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
    create_backup,
    detect_interrupted_restore,
    restore_backup,
    verify_backup,
)
from sam.memory.crypto import (
    SCRYPT_DEFAULT_N,
    SCRYPT_MIN_N,
    KeyManager,
    create_backup_key_envelope,
    unwrap_backup_dek,
)
from sam.memory.errors import (
    MemoryBackupError,
    MemoryConsentError,
    MemoryDatabaseError,
    MemoryKeyError,
    MemoryValidationError,
)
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


@pytest.fixture(autouse=True)
def _fast_scrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the cheapest allowed KDF cost; the real default has its own test."""
    monkeypatch.setitem(create_backup.__kwdefaults__, "scrypt_n", SCRYPT_MIN_N)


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
    if damage == "corrupt" and damaged == VECTOR_DB_FILENAME:
        assert _texts(base) == {"old", "new"}  # The index is rebuilt from the primary DB.
    elif damage == "corrupt":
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


@pytest.mark.parametrize("damage", ["missing", "empty"])
@pytest.mark.parametrize("vector_too", [True, False])
@pytest.mark.parametrize("allow_init", [True, False])
def test_lost_primary_database_is_reported_not_replaced(
    store: tuple[Path, Path], damage: str, vector_too: bool, allow_init: bool
) -> None:
    base, backup = store
    primary = base / PRIMARY_DB_FILENAME
    primary.unlink()
    if damage == "empty":
        primary.touch()
    if vector_too:
        (base / VECTOR_DB_FILENAME).unlink()

    mgr = _manager(base, allow_init=allow_init)
    for verify in (False, True):
        status = mgr.inspect_status(verify=verify)
        assert status["ok"] is False
        assert status["recovery_artifacts"]["recovery_required"] is True
    for operation in (mgr.open, mgr.list_active, mgr.reconcile):
        with pytest.raises(MemoryDatabaseError, match="missing or empty"):
            operation()
    assert not primary.exists() or primary.stat().st_size == 0
    assert (base / VECTOR_DB_FILENAME).exists() is not vector_too

    _restore(mgr, backup)
    mgr.close()
    assert _texts(base) == {"old"}


def test_lost_primary_database_can_be_wiped_and_started_over(store: tuple[Path, Path]) -> None:
    base, _ = store
    (base / PRIMARY_DB_FILENAME).unlink()
    _manager(base).wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE)
    with _manager(base, allow_init=True) as mgr:
        assert mgr.list_active() == []


def test_backup_and_restore_keep_original_dates(tmp_path: Path) -> None:
    base = tmp_path / "live"

    def snapshot(mgr: MemoryManager) -> tuple[dict[str, tuple[str, str]], list[dict[str, str]]]:
        records = {r.memory_id: (r.created_at, r.updated_at) for r in mgr.list_active()}
        return records, mgr._db.get_relations(first)

    with _manager(base, allow_init=True) as mgr:
        ids = [
            mgr.create(MemoryPayload(text=t), tier="long_term", user_approved=True).record.memory_id
            for t in ("one", "two")
        ]
        first = ids[0]
        mgr._db.add_relation(first, ids[1], "relates_to")
        time.sleep(0.02)
        mgr.update(first, MemoryPayload(text="one edited"))
        before = snapshot(mgr)
        assert before[0][first][0] < before[0][first][1]
        time.sleep(0.02)
        backup = mgr.create_backup(tmp_path / "backups", PASSPHRASE).backup_dir
        _restore(mgr, backup)
        assert snapshot(mgr) == before


@pytest.mark.parametrize("weak", ["", "x", "short phrase"[:11], "a" * 40, " " * 20 + "abcde"])
def test_new_backup_refuses_weak_passphrase(store: tuple[Path, Path], weak: str) -> None:
    base, backup = store
    existing = set(backup.parent.iterdir())
    with _manager(base) as mgr, pytest.raises(MemoryBackupError, match="(?i)passphrase"):
        mgr.create_backup(backup.parent, weak)
    assert set(backup.parent.iterdir()) == existing


def test_old_backup_with_weak_passphrase_and_kdf_still_restores(
    store: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, _ = store
    with _manager(base) as mgr:
        with monkeypatch.context() as patch:
            patch.setattr("sam.memory.backup.validate_new_backup_passphrase", lambda _: None)
            old = create_backup(
                base.parent / "old", mgr._db, mgr._vectors, mgr._embedder, "x", scrypt_n=32_768
            ).backup_dir
        assert mgr.verify_backup(old, "x").ok
        mgr.restore_backup(old, "x", confirmation=RESTORE_CONFIRMATION_PHRASE)
    assert _texts(base) == {"old", "new"}


def test_default_kdf_cost_is_strong_and_usable() -> None:
    assert SCRYPT_DEFAULT_N == 2**17
    envelope = create_backup_key_envelope(b"k" * 32, PASSPHRASE, backup_id="default-cost")
    assert envelope["kdf_params"]["n"] == SCRYPT_DEFAULT_N  # type: ignore[index]
    assert unwrap_backup_dek(envelope, PASSPHRASE) == b"k" * 32


def test_interactive_backup_passphrase_must_be_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    answers = iter(["same phrase 1", "same phrase 1", "first phrase", "typo phrase", "only once"])
    monkeypatch.setattr("getpass.getpass", lambda _: next(answers))
    assert _read_passphrase(from_stdin=False, confirm=True) == "same phrase 1"
    with pytest.raises(MemoryValidationError, match="do not match"):
        _read_passphrase(from_stdin=False, confirm=True)
    assert _read_passphrase(from_stdin=False) == "only once"
