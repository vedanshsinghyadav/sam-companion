"""A command that SAM mentions must work when it is pasted."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from sam.cli.hints import ready_to_paste
from sam.conversation.phrases import say
from sam.core.language import Language

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("language", [Language("english"), Language("hindi", True)])
@pytest.mark.parametrize(
    "command", ['sam pc app add "opera gx browser"', "sam pc site add youtube.com", "sam pc on"]
)
def test_the_command_is_found_in_every_language(
    monkeypatch: pytest.MonkeyPatch, language: Language, command: str
) -> None:
    monkeypatch.chdir(ROOT)
    assert ready_to_paste(say("pc_permission", language, note=command)) == f".\\{command}"
    assert ready_to_paste(say("pc_off", language)) == ".\\sam pc on"


def test_outside_the_project_folder_the_full_path_is_shown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert ready_to_paste("Type: sam pc on") == f'& "{sys.executable}" -m sam pc on'


def test_ordinary_sentences_have_no_command() -> None:
    assert ready_to_paste("I am Sam. PC games are fun.") == ""


@pytest.mark.skipif(
    sys.platform != "win32" or not (ROOT / ".venv" / "Scripts" / "python.exe").is_file(),
    reason="needs the project's own Python on Windows",
)
def test_the_short_command_really_runs(tmp_path: Path) -> None:
    shell = ["powershell", "-NoProfile", "-Command"]
    run = subprocess.run(  # noqa: S603
        [*shell, f'.\\sam --root "{tmp_path}" pc app add "no such app 123"'],
        cwd=ROOT, capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert "no such app 123" in run.stdout + run.stderr
    assert "not recognized" not in run.stdout + run.stderr
