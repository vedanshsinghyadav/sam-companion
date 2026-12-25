"""Help with software projects: look at them, open them in VS Code, run their tests."""

from __future__ import annotations

import os
import re

# Only VS Code, at its known place, without a shell.
import subprocess  # nosec B404
import time
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sam.pc_control import windows
from sam.pc_control.commands import RunCommand, prepare
from sam.pc_control.errors import PCControlError
from sam.pc_control.files import EditText, folder, read_text, walk
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.process import environment, find_program, run_program

_TOOLS = ("git", "code", "python", "node", "npm", "java", "dotnet", "docker", "gcc", "go",
          "cargo", "gh")  # fmt: skip
_SOURCE = {
    ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".jsx": "JavaScript", ".java": "Java", ".c": "C", ".h": "C", ".cpp": "C++", ".cs": "C#",
    ".go": "Go", ".rs": "Rust", ".html": "HTML", ".css": "CSS", ".sql": "SQL", ".kt": "Kotlin",
    ".php": "PHP", ".rb": "Ruby", ".sh": "Shell", ".ps1": "PowerShell",
}  # fmt: skip
_MARKS = {
    "pyproject.toml": "Python project", "requirements.txt": "Python requirements",
    "package.json": "Node project", "pom.xml": "Maven project", "Cargo.toml": "Rust project",
    "go.mod": "Go module", "Dockerfile": "Docker image", "README.md": "readme",
}  # fmt: skip
_TODO = re.compile(r"\b(?:TODO|FIXME|XXX)\b")


def find_vs_code() -> Path | None:
    """Find Code.exe itself: the `code` command is a batch file."""
    places = [
        Path(os.environ.get("LOCALAPPDATA", ""), "Programs", "Microsoft VS Code"),
        Path(os.environ.get("PROGRAMFILES", ""), "Microsoft VS Code"),
    ]
    if found := find_program("code.cmd"):
        places.append(found.parent.parent)
    return next((p / "Code.exe" for p in places if p.is_absolute() and (p / "Code.exe").is_file()),
                None)  # fmt: skip


def git_state(ctx: Context, project: Path) -> dict[str, Any] | None:
    """Read the branch and the changed files. None if there is no Git here."""
    if not any((p / ".git").exists() for p in (project, *project.parents)):
        return None
    try:
        command = prepare(ctx, "git status --porcelain=v1 --branch", project)
        if command.risk > Risk.READ:  # Its settings start programs, and nobody said yes to that.
            return {"branch": "not checked", "changed": [], "not_checked": True}
        done = run_program(ctx, [str(command.program), *command.args], project, 20)
    except PCControlError:
        return None
    if done.code != 0:
        return None
    first, *files = done.output.splitlines() or [""]
    return {"branch": first.removeprefix("## "), "changed": files[:200]}


class _DevAction(Action):
    permission = "development"


class Tools(_DevAction):
    id = "development.tools"
    about = "find programming tools on this computer"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Look for programming tools", "PATH")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        data = {name: str(p) if (p := find_program(name)) else None for name in _TOOLS}
        data["code"] = str(p) if (p := find_vs_code()) else None
        there = [name for name, place in data.items() if place]
        return Done(f"I found {', '.join(there) or 'none'}.", data)


class Inspect(_DevAction):
    id = "development.inspect"
    about = "report about a project: languages, size, Git state, open tasks"
    params = {"folder": "the project folder"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Inspect a project", str(folder(ctx, params["folder"])))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        project, languages, lines = Path(plan.target), Counter[str](), Counter[str]()
        todo, tests, total, biggest = 0, 0, 0, []
        for path in walk(ctx, project):
            total += 1
            language = _SOURCE.get(path.suffix.lower())
            if language is None or path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            count = text.count("\n") + 1
            languages[language] += 1
            lines[language] += count
            todo += len(_TODO.findall(text))
            tests += bool(re.match(r"test_|.*(?:_test|\.test|\.spec)\.", path.name))
            biggest.append((count, str(path.relative_to(project))))
        git = git_state(ctx, project)
        data = {
            "kind": [about for name, about in _MARKS.items() if (project / name).is_file()],
            "files": total,
            "languages": {n: {"files": c, "lines": lines[n]} for n, c in languages.most_common()},
            "test_files": tests,
            "open_tasks": todo,
            "biggest_files": [{"file": n, "lines": c} for c, n in sorted(biggest)[::-1][:5]],
            "git": git,
        }
        main = ", ".join(f"{n} {lines[n]} lines" for n, _ in languages.most_common(3))
        text = f"{project.name}: {total} files, {main or 'no source code'}, {tests} test files."
        if git:
            text += f" Git: {git['branch']}, {len(git['changed'])} changed files."
        return Done(text, data)


class OpenEditor(_DevAction):
    id = "development.open"
    about = "open a project in VS Code"
    params = {"folder": "the project folder"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        project, code = folder(ctx, params["folder"]), find_vs_code()
        if code is None:
            raise PCControlError("VS Code is not installed.")
        return self.plan(
            params, "Open a project in VS Code", str(project), Risk.LOW,
            changes=(f"VS Code shows {project}",), state=str(code), undo="close the window",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        subprocess.Popen(  # noqa: S603  # nosec B603
            [plan.state, plan.target], env=environment(), shell=False, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )  # fmt: skip
        return Done(f"I opened {Path(plan.target).name} in VS Code.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if any(windows.exe_of(pid).lower() == plan.state.lower()
                   for _, pid in windows.app_windows()):  # fmt: skip
                return Check(True, "a window of VS Code is open")
            ctx.check_cancelled()
            time.sleep(0.2)
        return Check(None, "I did not see a window of VS Code yet")


class RunTests(RunCommand):
    """The same engine as `terminal.run`, with the test command of the project."""

    id = "development.test"
    permission = "development"
    about = "run the tests of a project that you allowed to run"
    params = {"folder": "the project folder", "seconds": "optional: stop after this time"}

    def command(self, ctx: Context, params: Mapping[str, str]) -> Any:
        project = folder(ctx, params["folder"])
        if (project / "package.json").is_file() and not (project / "tests").is_dir():
            line = "npm test"
        elif any((project / n).exists() for n in ("pyproject.toml", "tests", "setup.cfg")):
            line = "python -m pytest -q"
        else:
            raise PCControlError("I don't know how to test this project.")
        return super().command(ctx, {"seconds": "600"} | dict(params) | {"command": line})

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        command, cwd, seconds = self.command(ctx, params)
        info = command.program.stat()
        return self.plan(
            params, "Run the tests of a project", str(cwd), command.risk,
            changes=(f"{command.program} {' '.join(command.args)}",
                     f"stops after {seconds:.0f} seconds"),
            state=[str(command.program), info.st_size, info.st_mtime_ns, list(command.args)],
            warnings=("This runs program code of the project.",),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        done = super().execute(ctx, plan)
        last = next((line for line in reversed(done.data["output"].splitlines()) if line), "")
        done.message = f"Tests: {last.strip('= ')[:200]}"
        return done


class Errors(_DevAction):
    id = "development.errors"
    about = "show the errors in a log file"
    params = {"path": "full path of the log file"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        from sam.pc_control.files import file

        return self.plan(params, "Look for errors in a log", str(file(ctx, params["path"])))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        lines = read_text(Path(plan.target)).splitlines()
        wanted = re.compile(r"\b(?:error|exception|traceback|failed|fatal|critical)\b", re.I)
        hits = [f"{n}: {line[:300]}" for n, line in enumerate(lines, 1) if wanted.search(line)]
        return Done(f"I found {len(hits)} lines with errors.", hits[-100:])


class ChangeCode(EditText):
    """Changes one passage of a source file, and says first how Git sees that file."""

    id = "development.change"
    permission = "development"
    about = "replace one passage in a source file, after showing the difference"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        from dataclasses import replace

        plan = super().scan(ctx, params)
        path = Path(plan.target)
        git = git_state(ctx, path.parent)
        warnings = plan.warnings
        if git is None:
            warnings += ("Git does not watch this file.",)
        elif git.get("not_checked"):
            warnings += ("I could not check whether this file has changes that are not committed.",)
        elif any(line.replace("/", "\\").strip('"').endswith(path.name) for line in git["changed"]):
            warnings += ("This file has changes that are not committed yet. They stay.",)
        return replace(plan, warnings=warnings)


ACTIONS = (Tools, Inspect, OpenEditor, RunTests, Errors, ChangeCode)
