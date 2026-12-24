"""Adversarial & crash-recovery tests for SAM V3 M6 Stage F memory wipe."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sam.memory.backup import (
    RESTORE_CONFIRMATION_PHRASE,
    create_backup,
    list_valid_backups,
    restore_backup,
)
from sam.memory.crypto import SCRYPT_MIN_N, KeyManager
from sam.memory.embeddings import HashedNgramEmbedder
from sam.memory.errors import (
    MemoryConsentError,
    MemoryKeyError,
    MemoryWipeError,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload
from sam.memory.wipe import (
    STAGE_BACKUPS_WIPED,
    STAGE_INTENT_RECORDED,
    STAGE_LIVE_WIPED,
    WIPE_ALL_CONFIRMATION_PHRASE,
    WIPE_JOURNAL_FILENAME,
    WIPE_LIVE_CONFIRMATION_PHRASE,
    detect_interrupted_wipe,
    wipe_memory,
)


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"W:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"W:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


class _SimulatedCrash(RuntimeError):
    """Sentinel exception representing abrupt interruption during wipe."""


def _make_manager(base: Path, *, allow_init: bool = True, dim: int = 64) -> MemoryManager:
    km = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    return MemoryManager(
        base,
        key_manager=km,
        embedder=HashedNgramEmbedder(dim=dim),
        allow_init=allow_init,
        allow_short_term_persistence=True,
        vector_dim=dim,
    )


def test_confirmation_phrases_strict_and_zero_mutation_on_reject(tmp_path: Path) -> None:
    base = tmp_path / "live_conf"
    backups = tmp_path / "bk_conf"
    backups.mkdir()
    with _make_manager(base) as mgr:
        rec = mgr.create(MemoryPayload(text="keep me safe")).record
        for bad in (
            "",
            "yes",
            "WIPE",
            " WIPE SAM MEMORY",
            "WIPE SAM MEMORY ",
            "wipe sam memory",
            WIPE_ALL_CONFIRMATION_PHRASE,  # wrong phrase for include_backups=False
            True,
        ):
            with pytest.raises(MemoryConsentError):
                mgr.wipe(confirmation=bad, include_backups=False)  # type: ignore[arg-type]
        for bad in (
            "",
            WIPE_LIVE_CONFIRMATION_PHRASE,  # wrong phrase for include_backups=True
            "WIPE SAM MEMORY AND BACKUPS ",
        ):
            with pytest.raises(MemoryConsentError):
                mgr.wipe(confirmation=bad, include_backups=True, backups_dir=backups)

        # Live manager and record remain completely intact.
        assert mgr.is_open is True
        assert mgr.get(rec.memory_id).payload.text == "keep me safe"
        assert not (base / WIPE_JOURNAL_FILENAME).exists()


def test_live_only_wipe_preserves_backups_and_unrelated_files(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base = tmp_path / "live_only"
    backups = tmp_path / "backups_keep"
    pw = "WIPE_KEEP_BACKUP_PW!"

    with caplog.at_level(logging.INFO, logger="sam.memory.wipe"), _make_manager(base) as mgr:
        rec = mgr.create(
            MemoryPayload(text="recoverable via backup"),
            tier="long_term",
            user_approved=True,
        ).record
        unrelated = base / "user_notes.txt"
        unrelated.write_text("do not touch", encoding="utf-8")

        b_res = create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            pw,
            scrypt_n=SCRYPT_MIN_N,
        )
        w_res = mgr.wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE, include_backups=False)
        assert w_res.mode == "live_only"
        assert w_res.backups_preserved is True
        assert w_res.external_copies_deleted is False
        assert w_res.physical_ssd_erasure_guaranteed is False
        assert "SSD/NVMe" in w_res.notice
        assert "independent" in w_res.notice.lower()
        assert mgr.is_open is False

        assert not (base / KEY_ENVELOPE_FILENAME).exists()
        assert not (base / PRIMARY_DB_FILENAME).exists()
        assert not (base / VECTOR_DB_FILENAME).exists()
        assert not (base / WIPE_JOURNAL_FILENAME).exists()
        assert unrelated.exists()
        assert base.exists()
        assert b_res.backup_dir.exists()
        assert len(list_valid_backups(backups)) == 1
        assert "recoverable via backup" not in caplog.text

    # Cannot reopen wiped store without allow_init / restore.
    with pytest.raises(MemoryKeyError):
        _make_manager(base, allow_init=False).open()

    # Independent backup can still restore cleanly after live-only wipe!
    km_f = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    from sam.memory.database import MemoryDatabase
    from sam.memory.vector_index import VectorIndex

    db_f = MemoryDatabase(base / PRIMARY_DB_FILENAME, km_f)
    vec_f = VectorIndex(base / VECTOR_DB_FILENAME, km_f, dim=64)
    restored = restore_backup(
        base,
        b_res.backup_dir,
        pw,
        confirmation=RESTORE_CONFIRMATION_PHRASE,
        key_manager=km_f,
        db=db_f,
        vectors=vec_f,
        protector=_MockDPAPI(),
    )
    assert restored.restored_primary_count == 1
    assert db_f.get(rec.memory_id).payload.text == "recoverable via backup"
    vec_f.close()
    db_f.close()


def test_backup_inclusive_wipe_preserves_external_and_unrelated_files(tmp_path: Path) -> None:
    base = tmp_path / "live_all"
    backups = tmp_path / "backups_all"
    external = tmp_path / "external_copy"
    external.mkdir()
    pw = "WIPE_ALL_PW!"

    with _make_manager(base) as mgr:
        mgr.create(MemoryPayload(text="wipe all test"))
        b_res = create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            pw,
            scrypt_n=SCRYPT_MIN_N,
        )
        # Simulate user-copied external backup and unrelated file in backups dir.
        shutil.copytree(b_res.backup_dir, external / b_res.backup_id)
        unrelated_bk = backups / "personal_photos"
        unrelated_bk.mkdir()
        (unrelated_bk / "pic.txt").write_text("keep", encoding="utf-8")

        w_res = mgr.wipe(
            confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
            include_backups=True,
            backups_dir=backups,
        )
        assert w_res.mode == "live_and_backups"
        assert w_res.backups_preserved is False
        assert w_res.external_copies_deleted is False
        assert w_res.physical_ssd_erasure_guaranteed is False
        assert "NOT deleted" in w_res.notice
        assert "SSD/NVMe" in w_res.notice
        assert b_res.backup_id in w_res.removed_backup_dirs
        assert not b_res.backup_dir.exists()
        assert unrelated_bk.exists()
        assert (external / b_res.backup_id).exists()
        assert backups.exists()


@pytest.mark.parametrize(
    "crash_stage",
    [STAGE_INTENT_RECORDED, STAGE_LIVE_WIPED, STAGE_BACKUPS_WIPED],
)
def test_interrupted_wipe_blocks_startup_until_explicit_confirmation(
    tmp_path: Path,
    crash_stage: str,
) -> None:
    base = tmp_path / f"crash_{crash_stage}"
    backups = tmp_path / f"bk_{crash_stage}"
    pw = "CRASH_WIPE_PW!"

    with _make_manager(base) as mgr:
        mgr.create(MemoryPayload(text="crash wipe record"))
        create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            pw,
            scrypt_n=SCRYPT_MIN_N,
        )

    def _boom(stage: str) -> None:
        if stage == crash_stage:
            raise _SimulatedCrash(stage)

    with pytest.raises(_SimulatedCrash):
        wipe_memory(
            base,
            confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
            include_backups=True,
            backups_dir=backups,
            crash_hook=_boom,
        )

    assert detect_interrupted_wipe(base) is True
    # Startup MUST fail closed and NEVER silently resume destructive wipe!
    with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
        _make_manager(base, allow_init=False).open()

    # Explicit confirmation completes remaining wipe idempotently.
    res = wipe_memory(
        base,
        confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
        include_backups=True,
        backups_dir=backups,
    )
    assert res.backups_preserved is False
    assert detect_interrupted_wipe(base) is False
    assert list_valid_backups(backups) == []


def test_corrupt_wipe_journal_overlap_junction_and_incognito_refused(tmp_path: Path) -> None:
    # 1. Incognito rejects wipe before creating directories.
    incog_dir = tmp_path / "incog_wipe"
    with pytest.raises(MemoryConsentError):
        MemoryManager(incog_dir, incognito=True).wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE)
    assert not incog_dir.exists()

    # 2. Corrupt wipe_journal.json fails closed on open().
    base_j = tmp_path / "corrupt_j"
    base_j.mkdir()
    (base_j / WIPE_JOURNAL_FILENAME).write_text("{bad-json", encoding="utf-8")
    with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
        _make_manager(base_j, allow_init=False).open()

    # 3. Overlapping / identical live & backups_dir refused.
    base_ov = tmp_path / "overlap"
    base_ov.mkdir()
    with pytest.raises(MemoryWipeError, match="distinct|overlap"):
        wipe_memory(
            base_ov,
            confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
            include_backups=True,
            backups_dir=base_ov,
        )
    nested_bk = base_ov / "backups"
    nested_bk.mkdir()
    with pytest.raises(MemoryWipeError, match="overlap"):
        wipe_memory(
            base_ov,
            confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
            include_backups=True,
            backups_dir=nested_bk,
        )

    # 4. Windows NTFS junction as backups_dir refused without touching external target.
    if sys.platform == "win32":
        cmd_exe = shutil.which("cmd")
        outside = tmp_path / "outside_target"
        outside.mkdir()
        (outside / "safe.txt").write_text("keep", encoding="utf-8")
        junc = tmp_path / "bk_junction"
        if cmd_exe:
            p = subprocess.run(  # noqa: S603
                [cmd_exe, "/c", "mklink", "/J", str(junc), str(outside)],
                capture_output=True,
                check=False,
                shell=False,
            )
            if p.returncode == 0:
                try:
                    with pytest.raises(MemoryWipeError, match="reparse point"):
                        wipe_memory(
                            tmp_path / "live_j",
                            confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
                            include_backups=True,
                            backups_dir=junc,
                        )
                    assert (outside / "safe.txt").exists()
                finally:
                    subprocess.run(  # noqa: S603
                        [cmd_exe, "/c", "rmdir", str(junc)],
                        capture_output=True,
                        check=False,
                        shell=False,
                    )


def test_manager_lifecycle_sync_after_wipe_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sam.memory.wipe as wipe_mod

    # 1. Failure during live-memory deletion -> is_open becomes False & reads fail closed.
    base_live = tmp_path / "lc_live"
    with _make_manager(base_live) as mgr:
        rec = mgr.create(MemoryPayload(text="live fail lifecycle")).record
        orig_unlink = Path.unlink

        def _fail_live_unlink(self: Path, *args: object, **kwargs: object) -> None:
            if self.name == PRIMARY_DB_FILENAME:
                raise OSError("simulated live lock")
            orig_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _fail_live_unlink)
        with pytest.raises(MemoryWipeError, match="Failed removing live"):
            mgr.wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE)
        monkeypatch.undo()

        assert mgr.is_open is False
        assert (base_live / WIPE_JOURNAL_FILENAME).exists()
        with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
            mgr.get(rec.memory_id)

    # 2. Failure during backup-inclusive deletion -> is_open becomes False & journal retained.
    base_bk = tmp_path / "lc_bk"
    bk_dir = tmp_path / "lc_bk_store"
    with _make_manager(base_bk) as mgr2:
        rec2 = mgr2.create(MemoryPayload(text="bk fail lifecycle")).record
        create_backup(
            bk_dir,
            mgr2._db,
            mgr2._vectors,
            mgr2._embedder,
            "LIFECYCLE_SYNC_PW",
            scrypt_n=SCRYPT_MIN_N,
        )

        def _fail_rm(root: Path, target: Path) -> None:
            raise OSError("simulated backup lock")

        monkeypatch.setattr(wipe_mod, "safe_rmtree_validated", _fail_rm)
        with pytest.raises(MemoryWipeError, match="Failed removing a SAM-managed backup"):
            mgr2.wipe(
                confirmation=WIPE_ALL_CONFIRMATION_PHRASE,
                include_backups=True,
                backups_dir=bk_dir,
            )
        monkeypatch.undo()

        assert mgr2.is_open is False
        assert (base_bk / WIPE_JOURNAL_FILENAME).exists()
        with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
            mgr2.get(rec2.memory_id)

    # 3. Failure during final journal cleanup -> is_open becomes False & journal retained.
    base_j = tmp_path / "lc_journal"
    with _make_manager(base_j) as mgr3:
        rec3 = mgr3.create(MemoryPayload(text="journal cleanup fail")).record
        orig_unlink3 = Path.unlink

        def _fail_journal_unlink(self: Path, *args: object, **kwargs: object) -> None:
            if self.name == WIPE_JOURNAL_FILENAME:
                raise OSError("simulated journal lock")
            orig_unlink3(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _fail_journal_unlink)
        with pytest.raises(MemoryWipeError, match="journal remains"):
            mgr3.wipe(confirmation=WIPE_LIVE_CONFIRMATION_PHRASE)
        monkeypatch.undo()

        assert mgr3.is_open is False
        assert (base_j / WIPE_JOURNAL_FILENAME).exists()
        with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
            mgr3.create(MemoryPayload(text="must not proceed"))
        with pytest.raises(MemoryWipeError, match="Interrupted wipe"):
            mgr3.get(rec3.memory_id)
