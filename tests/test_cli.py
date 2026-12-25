"""Tests for SAM V1 diagnostic CLI commands and error exit codes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sam.cli.main import main


@pytest.mark.parametrize(
    "cmd",
    [
        "version",
        "start",
        "health",
        "config",
        "modules",
        "resources",
        "personality",
        "diagnose",
        "shutdown",
    ],
)
def test_cli_valid_commands_succeed_json(
    temp_workspace: Path, capsys: pytest.CaptureFixture[str], cmd: str
) -> None:
    code = main(["--root", str(temp_workspace), "--json", cmd])
    out = capsys.readouterr().out
    assert code == 0, f"cmd={cmd} failed with out={out}"
    payload = json.loads(out)
    assert payload["ok"] is True or ("health" in payload and payload["health"]["ok"] is True)


def test_cli_module_toggle_roundtrip(
    temp_workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code_off = main(
        ["--root", str(temp_workspace), "--json", "modules", "--disable", "diagnostics"]
    )
    assert code_off == 0
    disabled = json.loads(capsys.readouterr().out)
    assert disabled["module"]["enabled"] is False

    code_on = main(["--root", str(temp_workspace), "--json", "modules", "--enable", "diagnostics"])
    assert code_on == 0
    enabled = json.loads(capsys.readouterr().out)
    assert enabled["module"]["enabled"] is True


def test_cli_invalid_command_exits_2(temp_workspace: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--root", str(temp_workspace), "nonexistent_cmd"])
    assert exc.value.code == 2


def test_cli_config_check_fails_on_corrupt_file(
    temp_workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (temp_workspace / "config" / "local_config.json").write_text("{bad", encoding="utf-8")
    code = main(["--root", str(temp_workspace), "--json", "config", "--check"])
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False


def test_cli_unexpected_exception_handled_cleanly(
    temp_workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(self):
        raise RuntimeError("unexpected crash")

    monkeypatch.setattr("sam.core.app.SamApp.start", boom)
    code = main(["--root", str(temp_workspace), "--json", "start"])
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert "unexpected crash" in out["error"]


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "0.9.0" in capsys.readouterr().out


def test_cli_modules_graph_succeeds(
    temp_workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--root", str(temp_workspace), "--json", "modules", "--graph"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert set(payload["start_order"]) == {
        "conversation",
        "avatar",
        "pc_control",
        "diagnostics",
        "memory",
        "personality",
        "resources",
        "voice",
    }
    assert len(payload["shutdown_order"]) == 8
