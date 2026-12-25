"""Run commands from a short list. Whatever is not on the list is refused.

A command is never given to a shell. It is split into a program and arguments, and every
argument is checked. Commands come from the user's own words, never from a model or a file.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sam.pc_control.errors import BlockedError, PCControlError, UncertainError
from sam.pc_control.files import folder
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.policy import inside, is_sensitive
from sam.pc_control.process import find_program, run_program

MAX_LENGTH = 1000
_ALLOWED = re.compile(r"[\w\-./\\:=@,+~ '\"()\[\]*?#]+\Z")
_SHELL_SIGNS = re.compile(r"[&|<>^%`;$!{}\r\n\0]")
Rule = Callable[[list[str]], Risk]

# Never, whatever the permissions are: shells, script hosts, disks, accounts, registry, services.
_NEVER = frozenset(
    ("cmd", "powershell", "pwsh", "powershell_ise", "wsl", "bash", "sh", "wscript", "cscript",
     "mshta", "rundll32", "regsvr32", "certutil", "bitsadmin", "format", "diskpart",
     "bcdedit", "bootrec", "reg", "regedit", "sc", "net", "net1", "netsh", "schtasks", "at",
     "takeown", "icacls", "cacls", "vssadmin", "wbadmin", "wmic", "shutdown", "del", "erase",
     "rd", "rmdir", "runas", "psexec", "cipher", "fsutil", "dism", "sfc", "msiexec",
     "installutil", "msbuild", "curl", "wget", "ssh", "scp", "ftp", "tftp", "attrib",
     "taskkill", "explorer", "start", "sudo", "gpupdate", "manage-bde", "defrag", "chkdsk",
     "nltest", "reagentc", "pnputil")
)  # fmt: skip


def _refuse(why: str) -> Risk:
    raise BlockedError(why)


_GIT_NEVER = ("--output", "--ext-diff", "--textconv", "--upload-pack", "--exec", "--open-files",
              "--show-signature", "--contents", "--ignore-submodules")  # fmt: skip
_GIT_COMMIT = {"-m", "-a", "-q", "-v", "--all", "--quiet", "--"}
# Git settings that name a program, which then runs even for a plain "git status".
_GIT_PROGRAMS = re.compile(
    r"(?:local|worktree)\t(?:filter\..*|diff\..*\.(?:textconv|command)|diff\.external|"
    r"gpg\..*|log\.showsignature|core\.(?:worktree|gitproxy|alternaterefscommand)|include.*)",
    re.I,
)


def _git(args: list[str]) -> Risk:
    if not args or args[0].startswith("-"):
        return _refuse("Please begin with a git command, such as: git status")
    name, rest = args[0], args[1:]
    for arg in rest:
        option = arg.partition("=")[0]
        # Git also understands the beginning of an option, such as --outp for --output.
        if option.startswith("-O") or len(option) > 2 and any(
            bad.startswith(option) or option.startswith(bad) for bad in _GIT_NEVER
        ):  # fmt: skip
            return _refuse(f"I don't use {option} with git.")
    if name in ("status", "log", "diff", "show", "blame", "ls-files", "shortlog", "describe",
                "rev-parse"):  # fmt: skip
        return Risk.READ
    options = [a for a in rest if a.startswith("-")]
    if name == "branch" and rest == options and set(options) <= {
        "-a", "-r", "-v", "-vv", "--all", "--list", "--show-current"
    }:  # fmt: skip
        return Risk.READ
    if name == "remote" and rest in ([], ["-v"]):
        return Risk.READ
    if name == "stash" and rest == ["list"]:
        return Risk.READ
    if name == "add" and rest:
        return Risk.LOW
    if name == "commit" and "-m" in rest and set(options) <= _GIT_COMMIT:
        return Risk.SENSITIVE
    return _refuse(
        f"I don't run 'git {name}' with these options. Pushing, merging, resetting, and deleting "
        "branches stay with you."
    )


def _python(args: list[str]) -> Risk:
    if args in (["--version"], ["-V"]):
        return Risk.READ
    if args[:1] == ["-m"] and args[1:2] and args[1] in ("pytest", "unittest"):
        return Risk.SENSITIVE
    if args[:2] == ["-m", "pip"]:
        return _pip(args[2:])
    if args and args[0].lower().endswith(".py") and not args[0].startswith("-"):
        return Risk.SENSITIVE
    return _refuse("With Python I only run tests or a .py file of the project.")


def _pip(args: list[str]) -> Risk:
    if args[:1] in (["list"], ["show"], ["check"], ["--version"]):
        return Risk.READ
    return _refuse("I only look at Python packages. Installing them stays with you.")


def _node(args: list[str]) -> Risk:
    if args in (["--version"], ["-v"]):
        return Risk.READ
    if args and args[0].lower().endswith((".js", ".mjs", ".cjs")):
        return Risk.SENSITIVE
    return _refuse("With Node I only run a script file of the project.")


def _npm(args: list[str]) -> Risk:
    if args in (["--version"], ["-v"], ["ls"], ["list"]):
        return Risk.READ
    if args == ["test"] or (args[:1] == ["run"] and len(args) == 2):
        return Risk.SENSITIVE
    return _refuse("With npm I only run the project's own scripts.")


def _ruff(args: list[str]) -> Risk:
    options = {a.partition("=")[0] for a in args if a.startswith("-")}
    if args[:1] == ["check"] and options <= {
        "--select", "--ignore", "--output-format", "--statistics", "--quiet", "-q"
    }:  # fmt: skip
        return Risk.READ
    return _refuse("I only run 'ruff check' without changing files.")


def _only(*allowed: list[str]) -> Rule:
    def rule(args: list[str]) -> Risk:
        if [a.lower() for a in args] in allowed:
            return Risk.READ
        return _refuse("I don't run this command with these options.")

    return rule


_RULES: dict[str, Rule] = {
    "git": _git,
    "python": _python,
    "py": _python,
    "pip": _pip,
    "pytest": lambda _args: Risk.SENSITIVE,
    "node": _node,
    "npm": _npm,
    "ruff": _ruff,
    "java": _only(["--version"], ["-version"]),
    "dotnet": _only(["--version"], ["--info"], ["--list-sdks"]),
    "gcc": _only(["--version"]),
    "go": _only(["version"]),
    "cargo": _only(["--version"]),
    "whoami": _only([]),
    "hostname": _only([]),
    "ipconfig": _only([], ["/all"]),
    "systeminfo": _only([]),
    "tasklist": _only([]),
    "netstat": _only([], ["-an"], ["-ano"]),
}


@dataclass(frozen=True, slots=True)
class Command:
    program: Path
    args: tuple[str, ...]
    risk: Risk
    name: str

    @property
    def shown(self) -> str:
        return " ".join([self.name, *(f'"{a}"' if " " in a else a for a in self.args)])


def split_command(line: str) -> list[str]:
    """Split a command line. Anything that only a shell understands is refused."""
    line = line.strip()
    if not line:
        raise PCControlError("Which command?")
    if len(line) > MAX_LENGTH:
        raise BlockedError("The command is too long.")
    if _SHELL_SIGNS.search(line) or not _ALLOWED.match(line):
        raise BlockedError("I run one plain command, without signs such as & | > % ; or $.")
    return split_words(line)


def split_words(line: str) -> list[str]:
    """Split at spaces outside of quotation marks. Backslashes are normal signs."""
    words, quote, inside_word = [""], "", False
    for sign in line:
        if quote:
            quote = "" if sign == quote else quote
            words[-1] += "" if not quote else sign
        elif sign in "\"'":
            quote, inside_word = sign, True
        elif sign.isspace():
            if words[-1] or inside_word:
                words.append("")
            inside_word = False
        else:
            words[-1] += sign
    if quote:
        raise BlockedError("A quotation mark is not closed.")
    return words if words[-1] or inside_word else words[:-1]


def classify(line: str) -> tuple[str, list[str], Risk]:
    """Return program, arguments, and risk. Raises `BlockedError` for everything else."""
    program, *args = split_command(line)
    if re.search(r"[\\/:]", program):
        raise BlockedError("Please give only the name of the program, without a path.")
    name = re.sub(r"\.(?:exe|cmd|bat|com)\Z", "", program.lower())
    if name in _NEVER:
        raise BlockedError(f"I never run '{name}': it could change or damage Windows.")
    rule = _RULES.get(name)
    if rule is None:
        raise BlockedError(
            f"'{name[:40]}' is not on my list of commands: {', '.join(sorted(_RULES))}."
        )
    return name, args, rule(args)


def check_arguments(ctx: Context, args: list[str], cwd: Path) -> None:
    """Every argument that could be a path must stay inside the project folder."""
    for arg in args:
        # "--file=x" and "HEAD:x" name a file too.
        for part in {arg, arg.partition("=")[2], arg.partition(":")[2].lstrip("\\/")}:
            if not part or part.startswith("-") or part.startswith("/") and len(part) < 6:
                continue
            looks_absolute = re.match(r"(?:[A-Za-z]:|[\\/~])", part)
            if ".." in re.split(r"[\\/]", part) or (
                looks_absolute and not inside(Path(part).expanduser().resolve(), cwd)
            ):
                raise BlockedError("The command must stay inside the project folder.")
            place = cwd / part
            if place.exists() and (
                not inside(place.resolve(), cwd) or not ctx.policy.readable(place.resolve())
            ):
                raise BlockedError(f"{part[:60]} is protected or leads outside the folder.")
            if is_sensitive(Path(part)):
                raise BlockedError(f"{part[:60]} may hold passwords or keys.")


def _starts_programs(ctx: Context, git: Path, cwd: Path) -> bool:
    """True if this project's own Git settings can start programs. Reading them starts none."""
    look = [str(git), "config", "--list", "--name-only", "--show-scope"]
    done = run_program(ctx, look, cwd, 10)
    return done.code != 0 or any(map(_GIT_PROGRAMS.match, done.output.splitlines()))


def prepare(ctx: Context, line: str, cwd: Path) -> Command:
    """Check a command, and find its program. A project's own Python is preferred."""
    name, args, risk = classify(line)
    check_arguments(ctx, args, cwd)
    program = None
    if name in ("python", "py", "pip", "pytest", "ruff"):
        own = cwd / ".venv" / "Scripts" / "python.exe"
        if own.is_file():
            risk = max(risk, Risk.SENSITIVE)  # It is a program that the project brought along.
            program = own
            args = args if name in ("python", "py") else ["-m", name, *args]
    if name == "pytest" and program is None:
        name, args = "python", ["-m", "pytest", *args]
    program = program or find_program(name, cwd)
    if program is None:
        raise PCControlError(f"'{name}' is not installed.")
    if name == "git":
        # A project may name programs in its git settings. These switches keep them off.
        if risk < Risk.SENSITIVE and _starts_programs(ctx, program, cwd):
            risk = Risk.SENSITIVE
        extra = ["--no-ext-diff", "--no-textconv"] if args[0] in ("diff", "show", "log") else []
        extra += ["--ignore-submodules=all"] if args[0] in ("status", "diff") else []
        extra += ["--no-textconv"] if args[0] == "blame" else []
        hooks = [] if risk > Risk.LOW else ["-c", "core.hooksPath=NUL"]
        args = ["--no-pager", "-c", "core.fsmonitor=false", *hooks, args[0], *extra, *args[1:]]
    if name == "ruff":
        at = args.index("check") + 1
        args = [*args[:at], "--no-fix", "--no-cache", *args[at:]]
    return Command(program, tuple(args), risk, line.split()[0])


class RunCommand(Action):
    id = "terminal.run"
    permission = "terminal"
    about = "run one command from the list of known ones in an allowed folder"
    params = {
        "folder": "the project folder",
        "command": "such as: git status",
        "seconds": "optional: stop after this time (5 to 1800, usually 120)",
    }

    def command(self, ctx: Context, params: Mapping[str, str]) -> tuple[Command, Path, float]:
        cwd = folder(ctx, params["folder"])
        command = prepare(ctx, params["command"], cwd)
        needed = "run" if command.risk == Risk.SENSITIVE else (
            "write" if command.risk == Risk.LOW else "read")  # fmt: skip
        ctx.policy.path(str(cwd), needed)
        seconds = params.get("seconds", "120").strip()
        if not seconds.isdigit() or not 5 <= int(seconds) <= 1800:
            raise PCControlError("seconds must be between 5 and 1800.")
        return command, cwd, float(seconds)

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        command, cwd, seconds = self.command(ctx, params)
        info = command.program.stat()
        sensitive = command.risk == Risk.SENSITIVE
        return self.plan(
            params, f"Run: {params['command'].strip()}", str(cwd), command.risk,
            changes=(f"{command.program} {' '.join(command.args)}",
                     f"stops after {seconds:.0f} seconds") if command.risk else (),
            state=[str(command.program), info.st_size, info.st_mtime_ns, list(command.args)],
            warnings=("This runs program code of the project, or programs that its settings "
                      "name. SAM cannot see in advance what "
                      "that code does.",) if sensitive else (),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        command, cwd, seconds = self.command(ctx, plan.params)
        done = run_program(ctx, [str(command.program), *command.args], cwd, seconds)
        if done.code is None:
            text = f"The command took longer than {seconds:.0f} seconds, so I stopped it."
            if plan.risk == Risk.READ:
                raise PCControlError(text)
            raise UncertainError(text)
        word = "finished" if done.code == 0 else f"ended with error code {done.code}"
        return Done(
            f"'{command.shown}' {word} after {done.seconds:.1f} s.",
            {"exit_code": done.code, "output": done.output},
        )

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        code = done.data["exit_code"]
        return Check(code == 0, "exit code 0" if code == 0 else done.message)


ACTIONS = (RunCommand,)
