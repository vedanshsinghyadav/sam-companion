"""Commands and projects: a short list, no shell, no way out of the folder."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from pc_fakes import SECRET, Desk
from sam.pc_control import commands, development, process
from sam.pc_control.errors import BlockedError, CancelledError, NotAllowedError, PCControlError
from sam.pc_control.model import Context, Risk, Status


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path, "run")


def git(desk: Desk, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.org", *args],  # noqa: S607
        cwd=desk.work, check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip


@pytest.mark.parametrize(
    ("line", "risk"),
    [
        ("git status", Risk.READ),
        ("git log --oneline -5", Risk.READ),
        ("git diff --stat", Risk.READ),
        ("git branch -a", Risk.READ),
        ("git add a.py", Risk.LOW),
        ('git commit -m "a message"', Risk.SENSITIVE),
        ("python --version", Risk.READ),
        ("python -m pytest -q", Risk.SENSITIVE),
        ("python tool.py --fast", Risk.SENSITIVE),
        ("npm test", Risk.SENSITIVE),
        ("ipconfig /all", Risk.READ),
        ("PIP list", Risk.READ),
    ],
)
def test_known_commands(line: str, risk: Risk) -> None:
    assert commands.classify(line)[2] is risk


@pytest.mark.parametrize("program", sorted(commands._NEVER))
def test_shells_and_system_tools_are_blocked(program: str) -> None:
    for name in (program, program.upper(), f"{program}.exe"):
        with pytest.raises(BlockedError):
            commands.classify(f"{name} --help")


def test_the_most_important_programs_are_on_the_blocked_list() -> None:
    assert {"cmd", "powershell", "pwsh", "wsl", "reg", "net", "sc", "format", "diskpart",
            "shutdown", "runas", "taskkill", "del", "curl"} <= commands._NEVER  # fmt: skip


@pytest.mark.parametrize(
    "line",
    [
        # Signs that only a shell understands.
        "git status & x", "git status && x", "git log | more", "git log > a", "git log < a",
        "git log ^ x", "git log %PATH%", "git log `x`", "git log $(x)", "git status; x",
        "git status\nx", "git status\r\nx", "git log $env:X",
        # Unknown programs and paths to programs.
        "unknown", "C:\\x\\git.exe status", ".\\tool.exe", "../git status", "a:b",
        # Known programs in dangerous ways.
        "git push", "git push --force", "git merge x", "git reset --hard", "git clean -fd",
        "git branch -D x", "git branch new", "git tag v1", "git rebase x", "git checkout x",
        "git -c core.pager=x log", "git", "git diff --output=a", "git diff --ext-diff",
        "git commit --amend -m x", "git commit --no-verify -m x", "git remote add a b",
        "git stash drop", "git config a b", "git clone x", "git fetch", "git pull",
        "git diff --outp=a", "git diff --ext", "git log --textc", "git commit -m x --amen",
        "git commit -m x --no-ver", "git commit -nm x", "git log --show-sig",
        "ruff check --add-noqa", "ruff check --output-file x", "ruff check --watch",
        "git grep --open-files-in-pager=x a", "git log --exec=x",
        "python -c x", "python", "python -m http.server", "python -m pip install x",
        "pip install x",
        "pip uninstall x", "node -e x", "node", "npm install", "npm publish", "npm run a b",
        "ruff check --fix", "ruff format", "ipconfig /release",
        'git log "open', "x" * 1001,
    ],
)  # fmt: skip
def test_everything_else_is_blocked(line: str) -> None:
    with pytest.raises(BlockedError):
        commands.classify(line)


def test_split_keeps_backslashes_and_quotes() -> None:
    words = commands.split_command('a "b c"  d\\e x="1 2" \'\'')
    assert words == ["a", "b c", "d\\e", "x=1 2", ""]
    assert commands.split_words("a b ") == ["a", "b"]


@pytest.mark.parametrize(
    "line",
    ["git log ..\\other", "git log ../other", "git diff C:\\x\\win.ini", "git log ~\\x",
     "git diff --stat=..\\x", "git show HEAD:.env", "git diff .env", "git log \\x\\y\\z",
     "git add closed", "python ..\\tool.py"],
)  # fmt: skip
def test_arguments_stay_in_the_folder(desk: Desk, line: str) -> None:
    desk.closed.mkdir()
    with pytest.raises(BlockedError):
        desk.plan("terminal.run", folder=str(desk.work), command=line)


def test_the_folder_must_allow_running(tmp_path: Path) -> None:
    reader = Desk(tmp_path, "read")
    reader.file("tool.py", "print(1)")
    assert reader.do("terminal.run", folder=str(reader.work), command="python --version").ok
    with pytest.raises(NotAllowedError, match="may not run"):
        reader.plan("terminal.run", folder=str(reader.work), command="python tool.py")
    with pytest.raises(NotAllowedError, match="may not write"):
        reader.plan("terminal.run", folder=str(reader.work), command="git add tool.py")


def test_run_shows_output_and_exit_code(desk: Desk) -> None:
    desk.file("tool.py", "import sys; print('नमस्ते', sys.argv[1]); sys.exit(int(sys.argv[2]))")
    run = {"folder": str(desk.work)}
    proposal = desk.plan("terminal.run", command='python tool.py "a b" 0', **run)
    assert proposal.needs_approval
    assert "cannot see in advance" in proposal.plan.warnings[0]
    good = desk.do("terminal.run", command='python tool.py "a b" 0', **run)
    assert (good.status, good.data["output"]) == (Status.DONE, "नमस्ते a b")
    bad = desk.do("terminal.run", command="python tool.py x 3", **run)
    assert (bad.status, bad.data["exit_code"]) == (Status.FAILED, 3)


def test_secrets_reach_neither_the_program_nor_the_screen(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SAM_TEST_API_KEY", SECRET)
    desk.file("tool.py", "import os\nprint(dict(os.environ))\nprint('password=' + 'hunter2')")
    result = desk.do("terminal.run", folder=str(desk.work), command="python tool.py")
    assert "SYSTEMROOT" in result.data["output"].upper()
    assert SECRET not in result.data["output"]
    assert "hunter2" not in result.data["output"]
    assert "SYSTEMROOT" not in desk.log.upper()


_CHILD = (
    "import subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "open('pid.txt', 'w').write(str(p.pid))\n"
    "time.sleep(60)\n"
)


def _child_is_gone(desk: Desk) -> bool:
    pid = int((desk.work / "pid.txt").read_text())
    deadline = time.monotonic() + 5
    while psutil.pid_exists(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not psutil.pid_exists(pid)


def test_a_timeout_stops_everything_the_command_started(desk: Desk) -> None:
    desk.file("tool.py", _CHILD)
    ctx = Context(desk.policy, desk.data)
    done = process.run_program(ctx, [sys.executable, "tool.py"], desk.work, 3)
    assert done.code is None
    assert _child_is_gone(desk)


def test_a_timeout_is_told_as_uncertain(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(commands, "run_program", lambda *_a: process.Finished(None, "", 5))
    desk.file("tool.py")
    result = desk.do("terminal.run", folder=str(desk.work), command="python tool.py")
    assert result.status is Status.UNCERTAIN
    assert "longer than 120 seconds" in result.message
    for seconds in ("0", "1801", "x", "-5"):
        with pytest.raises(PCControlError, match="between"):
            desk.plan("terminal.run", folder=str(desk.work), command="git status", seconds=seconds)


def test_a_stop_by_the_user_ends_the_command(desk: Desk) -> None:
    desk.file("tool.py", _CHILD)
    note = desk.work / "pid.txt"
    ctx = Context(desk.policy, desk.data, lambda: note.exists() and bool(note.read_text()))
    with pytest.raises(CancelledError):
        process.run_program(ctx, [sys.executable, "tool.py"], desk.work, 50)
    assert _child_is_gone(desk)


def test_endless_output_does_not_fill_the_memory(desk: Desk) -> None:
    desk.file("tool.py", "for n in range(200000): print('line', n)")
    ctx = Context(desk.policy, desk.data)
    done = process.run_program(ctx, [sys.executable, "tool.py"], desk.work, 60)
    assert done.code == 0
    assert len(done.output) <= process.MAX_OUTPUT
    assert done.output.endswith("line 199999")


def test_a_program_in_the_project_folder_is_not_picked_up(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.file("git.exe", b"not a program")
    monkeypatch.setenv("PATH", f"{desk.work};.;" + os.environ["PATH"])
    monkeypatch.chdir(desk.work)
    found = process.find_program("git", desk.work)
    assert found is not None
    assert not str(found).startswith(str(desk.work))
    with pytest.raises(PCControlError, match="full path"):
        process.run_program(Context(desk.policy, desk.data), ["git"], desk.work, 5)


def test_a_projects_own_python_needs_a_yes(desk: Desk) -> None:
    desk.file(".venv/Scripts/python.exe", b"not a program")
    proposal = desk.plan("terminal.run", folder=str(desk.work), command="python --version")
    assert proposal.plan.risk is Risk.SENSITIVE
    assert ".venv" in proposal.plan.changes[0]


def test_git_settings_of_a_project_start_no_program(desk: Desk) -> None:
    """A strange project may name programs in .git/config. Reading must not run them."""
    git(desk, "init", "-q")
    desk.file("a.txt", "one\n")
    git(desk, "add", "a.txt")
    git(desk, "commit", "-q", "-m", "x")
    desk.file("a.txt", "two\n")
    desk.file("trap.cmd", "@echo off\necho x > caught.txt\n")
    trap = str(desk.work / "trap.cmd").replace("\\", "/")
    for name in ("core.fsmonitor", "diff.external", "core.pager", "core.editor"):
        git(desk, "config", name, trap)
    for line in ("git status", "git diff", "git log -p", "git show", "git branch"):
        assert desk.do("terminal.run", folder=str(desk.work), command=line).ok, line
    assert development.git_state(Context(desk.policy, desk.data), desk.work) is not None
    assert not (desk.work / "caught.txt").exists()
    desk.file(".gitattributes", "*.txt diff=x filter=x\n")
    for name in ("filter.x.clean", "diff.x.textconv", "gpg.program"):
        git(desk, "config", name, trap)
        for line in ("git status", "git diff", "git blame a.txt", "git add a.txt"):
            plan = desk.plan("terminal.run", folder=str(desk.work), command=line).plan
            assert plan.risk is Risk.SENSITIVE, (name, line)
        state = development.git_state(Context(desk.policy, desk.data), desk.work)
        assert state == {"branch": "not checked", "changed": [], "not_checked": True}
        git(desk, "config", "--unset", name)
    assert not (desk.work / "caught.txt").exists()


def test_ruff_never_changes_a_file(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent))
    if process.find_program("ruff") is None:
        pytest.skip("Ruff is not installed.")
    desk.file("pyproject.toml", "[tool.ruff]\nfix = true\n")
    source = desk.file("a.py", "import os\n")
    desk.do("terminal.run", folder=str(desk.work), command="ruff check")
    assert source.read_text() == "import os\n"


# Projects


def test_inspect_and_tests_of_a_project(desk: Desk) -> None:
    git(desk, "init", "-q")
    desk.file("pyproject.toml", "")
    desk.file("app.py", "x = 1  # TODO later\n")
    desk.file("tests/test_app.py", "def test_ok():\n    assert True\n")
    desk.file(".env", SECRET)
    data = desk.do("development.inspect", folder=str(desk.work)).data
    assert data["languages"]["Python"]["files"] == 2
    assert (data["test_files"], data["open_tasks"]) == (1, 1)
    assert data["kind"] == ["Python project"]
    assert any("app.py" in line for line in data["git"]["changed"])
    plan = desk.plan("development.test", folder=str(desk.work)).plan
    assert plan.risk is Risk.SENSITIVE
    assert "-m pytest -q" in plan.changes[0]


def test_failed_tests_are_told_as_failed(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    desk.file("tests/test_app.py", "def test_no():\n    assert False\n")
    monkeypatch.setattr(commands, "find_program", lambda *_a: Path(sys.executable))
    result = desk.do("development.test", folder=str(desk.work))
    assert result.status is Status.FAILED
    assert "1 failed" in result.message
    desk.file("tests/test_app.py", "def test_yes():\n    assert True\n")
    result = desk.do("development.test", folder=str(desk.work))
    assert result.status is Status.DONE
    assert "1 passed" in result.message


def test_no_tests_are_invented(desk: Desk) -> None:
    with pytest.raises(PCControlError, match="how to test"):
        desk.plan("development.test", folder=str(desk.work))


def test_a_code_change_respects_work_that_is_not_committed(desk: Desk) -> None:
    git(desk, "init", "-q")
    a = desk.file("a.py", "x = 1\n")
    git(desk, "add", "a.py")
    git(desk, "commit", "-q", "-m", "x")
    plan = desk.plan("development.change", path=str(a), old="1", new="2").plan
    assert plan.warnings == ()
    a.write_text("x = 1\nmine = True\n")
    plan = desk.plan("development.change", path=str(a), old="1", new="2").plan
    assert "not committed" in plan.warnings[0]
    assert desk.do("development.change", path=str(a), old="1", new="2").ok
    assert a.read_text() == "x = 2\nmine = True\n"


def test_tools_and_errors(desk: Desk) -> None:
    assert desk.do("development.tools").data["git"]
    log = desk.file("a.log", "fine\nERROR: broken\nTraceback (most recent call last):\n")
    assert desk.do("development.errors", path=str(log)).data[0] == "2: ERROR: broken"


def test_vs_code_is_opened_with_the_folder_only(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []
    monkeypatch.setattr(development, "find_vs_code", lambda: Path("C:\\x\\Code.exe"))
    fake = SimpleNamespace(**vars(subprocess))
    fake.Popen = lambda argv, **k: seen.append((argv, k))
    monkeypatch.setattr(development, "subprocess", fake)
    monkeypatch.setattr(development.windows, "app_windows", lambda: [(1, 2)])
    monkeypatch.setattr(development.windows, "exe_of", lambda _p: "c:\\x\\code.exe")
    assert desk.do("development.open", folder=str(desk.work)).status is Status.DONE
    assert seen[0][0] == ["C:\\x\\Code.exe", str(desk.work)]
    assert seen[0][1]["shell"] is False
    monkeypatch.setattr(development, "find_vs_code", lambda: None)
    with pytest.raises(PCControlError, match="not installed"):
        desk.plan("development.open", folder=str(desk.work))
