"""Comprehensive adversarial & recovery tests for SAM V3 M6 Stage E backup/restore."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path

import pytest

from sam.memory.backup import (
    BACKUP_KEY_ENVELOPE_FILENAME,
    BACKUP_MANIFEST_FILENAME,
    BACKUP_MANIFEST_HMAC_FILENAME,
    BACKUP_PRIMARY_FILENAME,
    PREV_RESTORE_PREFIX,
    RESTORE_CONFIRMATION_PHRASE,
    RESTORE_STAGING_DIRNAME,
    ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
    STAGING_PREFIX,
    create_backup,
    detect_interrupted_restore,
    list_valid_backups,
    prune_backups,
    restore_backup,
    rollback_interrupted_restore,
    verify_backup,
)
from sam.memory.crypto import (
    SCRYPT_MIN_N,
    KeyManager,
    create_backup_key_envelope,
    generate_dek,
    unwrap_backup_dek,
    validate_scrypt_params,
)
from sam.memory.embeddings import HashedNgramEmbedder
from sam.memory.errors import (
    MemoryBackupError,
    MemoryConsentError,
    MemoryKeyError,
)
from sam.memory.fs_safety import (
    assert_no_reparse_point,
    ensure_safe_child_path,
    is_reparse_point_or_symlink,
    safe_rmtree_validated,
)
from sam.memory.manager import (
    KEY_ENVELOPE_FILENAME,
    PRIMARY_DB_FILENAME,
    VECTOR_DB_FILENAME,
    MemoryManager,
)
from sam.memory.models import MemoryPayload


class _MockDPAPI:
    def protect(self, secret: bytes) -> bytes:
        return b"B:" + secret[::-1]

    def unprotect(self, protected: bytes) -> bytes:
        if not protected.startswith(b"B:"):
            raise MemoryKeyError("Mock DPAPI decrypt failed.")
        return protected[2:][::-1]


class _SimulatedCrash(RuntimeError):
    """Sentinel exception for backup/restore crash injection."""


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


def test_scrypt_param_validation_before_allocation() -> None:
    assert validate_scrypt_params(16384, 8, 1) == (16384, 8, 1)
    assert validate_scrypt_params(32768, 8, 1) == (32768, 8, 1)

    for bad_n, bad_r, bad_p in [
        (8192, 8, 1),          # too small
        (524288, 8, 1),        # too large
        (20000, 8, 1),         # not power of 2
        (32768, 0, 1),         # r too small
        (32768, 32, 1),        # r too large
        (32768, 8, 0),         # p too small
        (32768, 8, 8),         # p too large
        (262144, 16, 4),       # > 256 MiB estimated memory
        (True, 8, 1),          # bool rejected
    ]:
        with pytest.raises(MemoryBackupError):
            validate_scrypt_params(bad_n, bad_r, bad_p)

    # Unsupported envelope format / algorithm rejected before Scrypt allocation.
    dek = generate_dek()
    env = create_backup_key_envelope(
        dek, "correct horse battery", backup_id="b1", key_version=1, n=SCRYPT_MIN_N
    )
    assert unwrap_backup_dek(env, "correct horse battery") == dek

    with pytest.raises(MemoryBackupError, match="wrong passphrase|tampered"):
        unwrap_backup_dek(env, "wrong passphrase")

    bad_ver = dict(env, format_version=99)
    with pytest.raises(MemoryBackupError, match="format version"):
        unwrap_backup_dek(bad_ver, "correct horse battery")

    bad_alg = dict(env, algorithm="pbkdf2")
    with pytest.raises(MemoryBackupError, match="algorithm"):
        unwrap_backup_dek(bad_alg, "correct horse battery")

    huge_params = dict(env, kdf_params={**env["kdf_params"], "n": 262144, "r": 16, "p": 4})  # type: ignore[index]
    with pytest.raises(MemoryBackupError, match="memory budget"):
        unwrap_backup_dek(huge_params, "correct horse battery")


def test_backup_create_verify_tamper_detection_and_privacy(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base = tmp_path / "live"
    backups = tmp_path / "backups"
    passphrase = "SUPER_STRONG_BACKUP_PASSPHRASE_!@#"
    sentinel = "PRIVATE_BACKUP_SENTINEL_777"

    with caplog.at_level(logging.INFO, logger="sam.memory.backup"), _make_manager(base) as mgr:
        r1 = mgr.create(
            MemoryPayload(text=f"important note {sentinel}"),
            tier="long_term",
            user_approved=True,
        ).record
        r2 = mgr.create(MemoryPayload(text="second hinglish note dost")).record
        mgr._db.add_relation(r1.memory_id, r2.memory_id, "relates_to")

        b_res = create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            passphrase,
            scrypt_n=SCRYPT_MIN_N,
        )
        assert b_res.backup_dir.is_dir()
        assert b_res.primary_record_count == 2
        assert b_res.vector_record_count == 2

        ver = verify_backup(b_res.backup_dir, passphrase)
        assert ver.ok is True
        assert ver.primary_record_count == 2
        assert ver.vector_record_count == 2

        # Wrong passphrase must fail closed.
        with pytest.raises(MemoryBackupError):
            verify_backup(b_res.backup_dir, "incorrect-passphrase")

        # Privacy check: no passphrase or memory plaintext in logs/manifest/envelope.
        assert passphrase not in caplog.text
        assert sentinel not in caplog.text
        assert sentinel not in (b_res.backup_dir / BACKUP_MANIFEST_FILENAME).read_text("utf-8")
        assert passphrase not in (b_res.backup_dir / BACKUP_KEY_ENVELOPE_FILENAME).read_text(
            "utf-8"
        )

        # Tamper manifest.json -> caught by manifest.hmac BEFORE trusting manifest fields!
        man_path = b_res.backup_dir / BACKUP_MANIFEST_FILENAME
        orig_man = man_path.read_bytes()
        man_path.write_bytes(orig_man.replace(b'"primary_record_count":2',
                                              b'"primary_record_count":9'))
        with pytest.raises(MemoryBackupError, match="HMAC"):
            verify_backup(b_res.backup_dir, passphrase)
        man_path.write_bytes(orig_man)

        # Tamper manifest.hmac -> fails closed.
        mac_path = b_res.backup_dir / BACKUP_MANIFEST_HMAC_FILENAME
        orig_mac = mac_path.read_text("utf-8")
        mac_path.write_text("00" * 32, encoding="utf-8")
        with pytest.raises(MemoryBackupError, match="HMAC"):
            verify_backup(b_res.backup_dir, passphrase)
        mac_path.write_text(orig_mac, encoding="utf-8")

        # Tamper primary DB file -> caught by SHA-256 hash mismatch!
        prim_path = b_res.backup_dir / BACKUP_PRIMARY_FILENAME
        orig_prim = prim_path.read_bytes()
        prim_path.write_bytes(orig_prim + b"\x00")
        with pytest.raises(MemoryBackupError, match="integrity mismatch"):
            verify_backup(b_res.backup_dir, passphrase)
        prim_path.write_bytes(orig_prim)

        # Verify passes again once original bytes restored.
        assert verify_backup(b_res.backup_dir, passphrase).ok is True


def test_backup_restore_after_live_rotation_and_simulated_live_wipe(tmp_path: Path) -> None:
    base = tmp_path / "live_rot"
    backups = tmp_path / "backups_rot"
    passphrase = "INDEPENDENT_BACKUP_KEY_PASS"

    with _make_manager(base) as mgr:
        created = mgr.create(
            MemoryPayload(text="original state before rotation"),
            tier="long_term",
            user_approved=True,
        ).record
        b_res = create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            passphrase,
            scrypt_n=SCRYPT_MIN_N,
        )
        # Rotate live DEK twice AND modify live data.
        mgr.rotate_keys()
        mgr.rotate_keys()
        mgr.update(created.memory_id, MemoryPayload(text="modified after rotation"))

        # Destructive restore requires exact confirmation phrase.
        with pytest.raises(MemoryConsentError):
            mgr.restore_backup(b_res.backup_dir, passphrase, confirmation="YES")
        assert mgr.get(created.memory_id).payload.text == "modified after rotation"

        # Restore succeeds independently of live rotated keys (v3).
        r_res = mgr.restore_backup(
            b_res.backup_dir,
            passphrase,
            confirmation=RESTORE_CONFIRMATION_PHRASE,
        )
        assert r_res.restored_primary_count == 1
        assert mgr.get(created.memory_id).payload.text == "original state before rotation"
        assert mgr.verify_consistency()["ok"] is True

    # Simulate total live wipe (delete live key.envelope + DBs + sidecars), then restore!
    for item in base.iterdir():
        if item.is_file():
            item.unlink()

    km_fresh = KeyManager(
        base / KEY_ENVELOPE_FILENAME,
        protector=_MockDPAPI(),
        existing_db_paths=(base / PRIMARY_DB_FILENAME, base / VECTOR_DB_FILENAME),
    )
    from sam.memory.database import MemoryDatabase
    from sam.memory.vector_index import VectorIndex

    db_fresh = MemoryDatabase(base / PRIMARY_DB_FILENAME, km_fresh)
    vec_fresh = VectorIndex(base / VECTOR_DB_FILENAME, km_fresh, dim=64)
    restored = restore_backup(
        base,
        b_res.backup_dir,
        passphrase,
        confirmation=RESTORE_CONFIRMATION_PHRASE,
        key_manager=km_fresh,
        db=db_fresh,
        vectors=vec_fresh,
        protector=_MockDPAPI(),
    )
    assert restored.restored_primary_count == 1
    assert db_fresh.get(created.memory_id).payload.text == "original state before rotation"
    vec_fresh.close()
    db_fresh.close()


def test_backup_crash_cleanup_isolation_and_restore_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = tmp_path / "live_crash"
    backups = tmp_path / "backups_crash"
    passphrase = "CRASH_TEST_PASS_123"
    backups.mkdir(parents=True, exist_ok=True)
    # Create an unrelated staging folder representing another active operation.
    other_staging = backups / f"{STAGING_PREFIX}other-active-op"
    other_staging.mkdir()

    with _make_manager(base) as mgr:
        rec = mgr.create(MemoryPayload(text="live durable value")).record

        # Crash before publish: own staging cleaned, OTHER active staging untouched!
        def _crash_pub(stage: str) -> None:
            if stage == "BEFORE_PUBLISH":
                raise _SimulatedCrash("crash before publish")

        with pytest.raises(_SimulatedCrash):
            create_backup(
                backups,
                mgr._db,
                mgr._vectors,
                mgr._embedder,
                passphrase,
                scrypt_n=SCRYPT_MIN_N,
                crash_hook=_crash_pub,
            )
        assert other_staging.exists()
        assert list_valid_backups(backups) == []

        # Create a real valid backup, then modify live data and inject restore swap crash.
        b_res = create_backup(
            backups,
            mgr._db,
            mgr._vectors,
            mgr._embedder,
            passphrase,
            scrypt_n=SCRYPT_MIN_N,
        )
        mgr.update(rec.memory_id, MemoryPayload(text="live newer value"))

        def _crash_swap(stage: str) -> None:
            if stage == "RESTORE_SWAPPED":
                raise _SimulatedCrash("crash right after swap")

        with pytest.raises(MemoryBackupError, match="rolled back"):
            restore_backup(
                base,
                b_res.backup_dir,
                passphrase,
                confirmation=RESTORE_CONFIRMATION_PHRASE,
                key_manager=mgr._key_manager,
                db=mgr._db,
                vectors=mgr._vectors,
                crash_hook=_crash_swap,
            )

        # Rollback must have restored the live newer value completely intact!
        assert mgr.get(rec.memory_id).payload.text == "live newer value"
        assert mgr.verify_consistency()["ok"] is True

        # Simulated Windows file lock during restore preserves live data.
        orig_replace = os.replace

        def _fail_replace(src: Path | str, dst: Path | str) -> None:
            if Path(src) == base / PRIMARY_DB_FILENAME:
                raise OSError("simulated Windows lock")
            orig_replace(src, dst)

        monkeypatch.setattr("sam.memory.backup.os.replace", _fail_replace)
        with pytest.raises(MemoryBackupError, match="rolled back|lock"):
            restore_backup(
                base,
                b_res.backup_dir,
                passphrase,
                confirmation=RESTORE_CONFIRMATION_PHRASE,
                key_manager=mgr._key_manager,
                db=mgr._db,
                vectors=mgr._vectors,
            )
        monkeypatch.undo()
        assert mgr.get(rec.memory_id).payload.text == "live newer value"


def test_backup_retention_and_incognito_refusal(tmp_path: Path) -> None:
    incog = MemoryManager(tmp_path / "incog", incognito=True)
    with pytest.raises(MemoryConsentError):
        incog.create_backup(tmp_path / "b", "pw")
    with pytest.raises(MemoryConsentError):
        incog.verify_backup(tmp_path / "b", "pw")
    with pytest.raises(MemoryConsentError):
        incog.restore_backup(tmp_path / "b", "pw", confirmation=RESTORE_CONFIRMATION_PHRASE)

    base = tmp_path / "live_ret"
    backups = tmp_path / "backups_ret"
    pw = "RETENTION_PW_999"

    with _make_manager(base) as mgr:
        mgr.create(MemoryPayload(text="retention record"))
        # Add an incomplete/invalid folder — must never be counted or trigger pruning.
        broken = backups / "20200101T000000Z-broken"
        broken.mkdir(parents=True)
        (broken / BACKUP_MANIFEST_FILENAME).write_text("{}", encoding="utf-8")

        created_ids: list[str] = []
        for _ in range(6):
            r = create_backup(
                backups,
                mgr._db,
                mgr._vectors,
                mgr._embedder,
                pw,
                retain=5,
                scrypt_n=SCRYPT_MIN_N,
            )
            created_ids.append(r.backup_id)
            time.sleep(0.01)

        valid = list_valid_backups(backups)
        assert len(valid) == 5
        # Oldest valid backup must have been pruned, newest 5 kept.
        assert created_ids[0] not in {p.name for p in valid}
        assert created_ids[-1] in {p.name for p in valid}
        # Cannot prune below retain=1.
        with pytest.raises(MemoryBackupError):
            prune_backups(backups, retain=0)
        # Verify backup SQLite DBs remain healthy.
        conn = sqlite3.connect(str(valid[-1] / BACKUP_PRIMARY_FILENAME))
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        conn.close()


def test_interrupted_restore_detection_and_explicit_rollback(tmp_path: Path) -> None:
    base = tmp_path / "live_int"
    with _make_manager(base) as mgr:
        rec = mgr.create(
            MemoryPayload(text="original durable record"),
            tier="long_term",
            user_approved=True,
        ).record
        mid = rec.memory_id

    # Simulate abrupt OS kill leaving restore_staging/ alone.
    staging = base / RESTORE_STAGING_DIRNAME
    staging.mkdir()
    (staging / "partial.tmp").write_bytes(b"partial")

    mgr_blocked = _make_manager(base, allow_init=False)
    with pytest.raises(MemoryBackupError, match="Interrupted restore"):
        mgr_blocked.open()
    assert mgr_blocked.is_open is False
    assert staging.exists()

    # Simulate abrupt OS kill after moving live DBs + key.envelope to .prev.restore.*
    prev_p = base / f"{PREV_RESTORE_PREFIX}memory.sqlite"
    prev_v = base / f"{PREV_RESTORE_PREFIX}vector_index.sqlite"
    prev_e = base / f"{PREV_RESTORE_PREFIX}key.envelope"
    (base / PRIMARY_DB_FILENAME).rename(prev_p)
    (base / VECTOR_DB_FILENAME).rename(prev_v)
    (base / KEY_ENVELOPE_FILENAME).rename(prev_e)
    (base / PRIMARY_DB_FILENAME).write_bytes(b"half-written")

    artifacts = detect_interrupted_restore(base)
    assert RESTORE_STAGING_DIRNAME in artifacts
    assert prev_p.name in artifacts

    # Wrong confirmation phrase must refuse without touching artifacts.
    with pytest.raises(MemoryConsentError):
        rollback_interrupted_restore(base, confirmation="NO")
    assert prev_p.exists()

    # Explicit rollback restores original DBs + envelope and cleans staging.
    restored = rollback_interrupted_restore(
        base,
        confirmation=ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
        protector=_MockDPAPI(),
    )
    assert set(restored) == {PRIMARY_DB_FILENAME, VECTOR_DB_FILENAME, KEY_ENVELOPE_FILENAME}
    assert detect_interrupted_restore(base) == []

    # Idempotent second call.
    assert (
        rollback_interrupted_restore(
            base,
            confirmation=ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
            protector=_MockDPAPI(),
        )
        == []
    )

    with _make_manager(base, allow_init=False) as mgr_ok:
        assert mgr_ok.get(mid).payload.text == "original durable record"


def test_path_traversal_and_windows_junction_rejected(tmp_path: Path) -> None:
    import subprocess
    import sys

    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("do not delete", encoding="utf-8")

    # Traversal & root-equal checks.
    with pytest.raises(MemoryBackupError):
        ensure_safe_child_path(root, root)
    with pytest.raises(MemoryBackupError, match="traversal"):
        ensure_safe_child_path(root, root / ".." / "outside")

    if sys.platform == "win32":
        import shutil

        cmd_exe = shutil.which("cmd")
        if cmd_exe:
            junction = root / "link_to_outside"
            proc = subprocess.run(  # noqa: S603
                [cmd_exe, "/c", "mklink", "/J", str(junction), str(outside)],
                capture_output=True,
                text=True,
                check=False,
                shell=False,
            )
            if proc.returncode == 0:
                try:
                    assert is_reparse_point_or_symlink(junction) is True
                    with pytest.raises(MemoryBackupError, match="reparse point"):
                        assert_no_reparse_point(junction)
                    with pytest.raises(MemoryBackupError, match="reparse point"):
                        safe_rmtree_validated(root, junction)
                    with pytest.raises(MemoryBackupError, match="reparse point"):
                        verify_backup(junction, "pw")
                    # Outside target must remain completely untouched.
                    assert (outside / "secret.txt").exists()
                finally:
                    # Remove junction link only (rmdir on junction never deletes target contents).
                    subprocess.run(  # noqa: S603
                        [cmd_exe, "/c", "rmdir", str(junction)],
                        capture_output=True,
                        check=False,
                        shell=False,
                    )


def test_prune_backups_requires_passphrase_and_skips_corrupted(tmp_path: Path) -> None:
    base = tmp_path / "live_pr"
    backups = tmp_path / "backups_pr"
    pw = "VERIFY_BEFORE_PRUNE_PW"

    with _make_manager(base) as mgr:
        mgr.create(MemoryPayload(text="verified retention record"))
        ids: list[str] = []
        for _ in range(6):
            r = create_backup(
                backups,
                mgr._db,
                mgr._vectors,
                mgr._embedder,
                pw,
                retain=10,
                scrypt_n=SCRYPT_MIN_N,
            )
            ids.append(r.backup_id)

        # Corrupt the 2nd backup's manifest HMAC (still structurally complete!).
        corrupt_dir = backups / ids[1]
        (corrupt_dir / BACKUP_MANIFEST_HMAC_FILENAME).write_text("ff" * 32, encoding="utf-8")

        # Missing or wrong passphrase must NOT prune anything!
        assert prune_backups(backups, retain=1, passphrase=None) == ()
        assert prune_backups(backups, retain=1, passphrase="wrong-password") == ()
        assert len(list_valid_backups(backups)) == 6

        # With valid passphrase and retain=3: there are 5 verified backups (ids[0],2,3,4,5).
        # Must prune oldest 2 verified (ids[0], ids[2]) and NEVER touch corrupted ids[1]!
        pruned = prune_backups(backups, retain=3, passphrase=pw, expected_dim=64)
        assert set(pruned) == {ids[0], ids[2]}
        assert corrupt_dir.exists()
        assert (backups / ids[3]).exists()
        assert (backups / ids[4]).exists()
        assert (backups / ids[5]).exists()
