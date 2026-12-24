"""Comprehensive CLI tests for `sam memory` commands (SAM V3 M7b)."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sam.cli.main import main
from sam.core.config import DEFAULT_CONFIG
from sam.memory.backup import RESTORE_CONFIRMATION_PHRASE
from sam.memory.wipe import WIPE_ALL_CONFIRMATION_PHRASE, WIPE_LIVE_CONFIRMATION_PHRASE


def _run_cli(
    root: Path,
    args: list[str],
    capsys: pytest.CaptureFixture[str],
    *,
    stdin_text: str | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None,
) -> tuple[int, dict[str, object]]:
    if stdin_text is not None and monkeypatch is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin_text))
    code = main(["--root", str(root), "--json", "memory", *args])
    out = capsys.readouterr().out
    return code, json.loads(out)


def _write_local_config(root: Path, *, incognito: bool = False, short_term: bool = False) -> None:
    cfg_dir = root / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["memory"]["incognito"] = incognito
    cfg["memory"]["allow_short_term_persistence"] = short_term
    (cfg_dir / "local_config.json").write_text(json.dumps(cfg), encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Uses real Windows DPAPI")
def test_cli_full_lifecycle_status_crud_rotate_export_backup_restore_wipe(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "cli_ws"
    root.mkdir()
    _write_local_config(root, short_term=True)

    # 1. Status before init: truthful not_checked / unknown, zero files created.
    code, st = _run_cli(root, ["status"], capsys)
    assert code == 0
    assert st["verification"]["status"] == "not_checked"  # type: ignore[index]
    assert st["verification"]["integrity"] == "unknown"  # type: ignore[index]
    assert not (root / "data" / "memory").exists()

    # 2. Init creates DPAPI envelope and empty DBs.
    code, init_res = _run_cli(root, ["init"], capsys)
    assert code == 0
    assert init_res["initialized"] is True

    # Duplicate init must fail closed.
    code, _ = _run_cli(root, ["init"], capsys)
    assert code == 1

    # 3. Create requires explicit consent flag in non-interactive mode.
    code, _ = _run_cli(
        root,
        ["create", "--tier", "long_term", "--text-stdin"],
        capsys,
        stdin_text="should reject without approve",
        monkeypatch=monkeypatch,
    )
    assert code == 1

    code, _ = _run_cli(
        root,
        ["create", "--tier", "short_term", "--text-stdin"],
        capsys,
        stdin_text="should reject without consent",
        monkeypatch=monkeypatch,
    )
    assert code == 1

    # Valid long-term create via stdin.
    sentinel_note = "CLI_SENTINEL_MEMORY_HINGLISH_DOST"
    code, cr = _run_cli(
        root,
        ["create", "--tier", "long_term", "--approve", "--text-stdin", "--tags", "cli,test"],
        capsys,
        stdin_text=sentinel_note,
        monkeypatch=monkeypatch,
    )
    assert code == 0
    assert cr["index_status"] == "indexed"
    mid = str(cr["memory_id"])

    # 4. Status --verify reports real verified state.
    code, st_v = _run_cli(root, ["status", "--verify"], capsys)
    assert code == 0
    assert st_v["verification"]["status"] == "verified"  # type: ignore[index]
    assert st_v["verification"]["active_record_count"] == 1  # type: ignore[index]

    # 5. List is metadata-only by default; --show-text includes decrypted text.
    code, ls_meta = _run_cli(root, ["list"], capsys)
    assert code == 0
    assert sentinel_note not in json.dumps(ls_meta)
    code, ls_text = _run_cli(root, ["list", "--show-text"], capsys)
    assert code == 0
    assert sentinel_note in json.dumps(ls_text)

    # 6. Get & Search (honest lexical label).
    code, got = _run_cli(root, ["get", mid], capsys)
    assert code == 0
    assert got["text"] == sentinel_note

    code, sr = _run_cli(root, ["search", "HINGLISH DOST"], capsys)
    assert code == 0
    assert "not neural" in str(sr["embedding_provider"])
    assert sr["count"] == 1

    # 7. Update via stdin & Reconcile & Rotate.
    code, up = _run_cli(
        root,
        ["update", mid, "--text-stdin"],
        capsys,
        stdin_text="UPDATED_CLI_MEMORY_TEXT",
        monkeypatch=monkeypatch,
    )
    assert code == 0
    assert up["index_status"] == "indexed"

    code, rec = _run_cli(root, ["reconcile"], capsys)
    assert code == 0
    assert rec["ok"] is True

    code, rot = _run_cli(root, ["rotate"], capsys)
    assert code == 0
    assert rot["to_key_version"] == 2

    # 8. Export safeguards (confirmation, overwrite, ancestor junction refusal).
    out_file = tmp_path / "exp" / "memories.json"
    code, _ = _run_cli(root, ["export", "--out", str(out_file)], capsys)
    assert code == 1
    assert not out_file.exists()

    code, exp = _run_cli(root, ["export", "--out", str(out_file), "--confirm-plaintext"], capsys)
    assert code == 0
    assert exp["record_count"] == 1
    assert out_file.is_file()

    # Overwrite refused without --overwrite, allowed with --overwrite.
    code, _ = _run_cli(root, ["export", "--out", str(out_file), "--confirm-plaintext"], capsys)
    assert code == 1
    code, exp_ow = _run_cli(
        root,
        ["export", "--out", str(out_file), "--confirm-plaintext", "--overwrite"],
        capsys,
    )
    assert code == 0
    assert exp_ow["record_count"] == 1

    # Ancestor NTFS junction refused before writing nested export file.
    cmd_exe = shutil.which("cmd")
    if cmd_exe:
        outside = tmp_path / "ext_root"
        outside.mkdir()
        junc = tmp_path / "ancestor_junc"
        p = subprocess.run(  # noqa: S603
            [cmd_exe, "/c", "mklink", "/J", str(junc), str(outside)],
            capture_output=True,
            check=False,
            shell=False,
        )
        if p.returncode == 0:
            try:
                nested_target = junc / "sub" / "export.json"
                code, _ = _run_cli(
                    root,
                    ["export", "--out", str(nested_target), "--confirm-plaintext"],
                    capsys,
                )
                assert code == 1
                assert not (outside / "sub" / "export.json").exists()
            finally:
                subprocess.run(  # noqa: S603
                    [cmd_exe, "/c", "rmdir", str(junc)],
                    capture_output=True,
                    check=False,
                    shell=False,
                )

    # 9. Backup, verify, delete, restore (passphrase via stdin, never argv).
    pw = "CLI_BACKUP_PASSPHRASE_STRONG!"
    code, bk = _run_cli(
        root,
        ["backup", "--passphrase-stdin"],
        capsys,
        stdin_text=pw,
        monkeypatch=monkeypatch,
    )
    assert code == 0
    assert pw not in json.dumps(bk)
    bk_dir = str(bk["backup_dir"])

    code, vr = _run_cli(
        root,
        ["verify", bk_dir, "--passphrase-stdin"],
        capsys,
        stdin_text=pw,
        monkeypatch=monkeypatch,
    )
    assert code == 0
    assert vr["ok"] is True

    code, dl = _run_cli(root, ["delete", mid], capsys)
    assert code == 0
    assert dl["status"] == "deleted"

    # Restore rejects wrong confirmation phrase.
    code, _ = _run_cli(
        root,
        ["restore", bk_dir, "--confirm", "NO", "--passphrase-stdin"],
        capsys,
        stdin_text=pw,
        monkeypatch=monkeypatch,
    )
    assert code == 1

    # Valid restore brings record back cleanly.
    code, rs = _run_cli(
        root,
        ["restore", bk_dir, "--confirm", RESTORE_CONFIRMATION_PHRASE, "--passphrase-stdin"],
        capsys,
        stdin_text=pw,
        monkeypatch=monkeypatch,
    )
    assert code == 0
    assert rs["restored_primary_count"] == 1

    # 10. Wipe refuses wrong phrase, live-only preserves backup, full wipe removes backup.
    code, _ = _run_cli(root, ["wipe", "--confirm", "WRONG"], capsys)
    assert code == 1

    code, wp_live = _run_cli(
        root,
        ["wipe", "--confirm", WIPE_LIVE_CONFIRMATION_PHRASE],
        capsys,
    )
    assert code == 0
    assert wp_live["backups_preserved"] is True
    assert wp_live["physical_ssd_erasure_guaranteed"] is False
    assert Path(bk_dir).exists()

    code, wp_all = _run_cli(
        root,
        ["wipe", "--include-backups", "--confirm", WIPE_ALL_CONFIRMATION_PHRASE],
        capsys,
    )
    assert code == 0
    assert wp_all["backups_preserved"] is False
    assert not Path(bk_dir).exists()


def test_cli_incognito_and_missing_text_stdin_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "incog_cli"
    root.mkdir()
    _write_local_config(root, incognito=True, short_term=True)

    for args in (
        ["init"],
        ["create", "--tier", "long_term", "--approve", "--text-stdin"],
        ["export", "--out", str(tmp_path / "x.json"), "--confirm-plaintext"],
        ["wipe", "--confirm", WIPE_LIVE_CONFIRMATION_PHRASE],
    ):
        code, _ = _run_cli(root, args, capsys)
        assert code == 1
    assert not (root / "data" / "memory").exists()


def test_cli_capability_gate_nontty_input_and_recovery_status(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "cap_cli"
    root.mkdir()
    _write_local_config(root, short_term=False)

    # Short-term capability disabled rejects even when --consent is passed.
    code, _ = _run_cli(
        root,
        ["create", "--tier", "short_term", "--consent", "--text-stdin"],
        capsys,
        stdin_text="blocked by capability",
        monkeypatch=monkeypatch,
    )
    assert code == 1

    # Non-TTY long-term create without --text-stdin fails cleanly.
    code, _ = _run_cli(
        root,
        ["create", "--tier", "long_term", "--approve"],
        capsys,
        stdin_text="",
        monkeypatch=monkeypatch,
    )
    assert code == 1

    # Status reports recovery artifacts with exit code 1 and preserves them untouched.
    mem_dir = root / "data" / "memory"
    mem_dir.mkdir(parents=True)
    wj = mem_dir / "wipe_journal.json"
    wj.write_text("{}", encoding="utf-8")
    rs = mem_dir / "restore_staging"
    rs.mkdir()
    code, st = _run_cli(root, ["status"], capsys)
    assert code == 1
    assert st["recovery_artifacts"]["recovery_required"] is True  # type: ignore[index]
    assert st["recovery_artifacts"]["interrupted_wipe"] is True  # type: ignore[index]
    assert wj.exists() and rs.exists()
