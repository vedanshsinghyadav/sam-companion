"""Start a known program without a shell, watch it, and stop it with everything it started."""

from __future__ import annotations

import contextlib
import os
import shutil

# No shell; the program is an absolute path that `commands` or `documents` has checked.
import subprocess  # nosec B404
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import psutil

from sam.core.logging_setup import redact_text
from sam.pc_control.errors import CancelledError, PCControlError
from sam.pc_control.model import Context
from sam.pc_control.policy import inside

MAX_OUTPUT = 200_000
# Everything else, such as keys in environment variables, stays with the user.
_ENVIRONMENT = (
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "OS", "LANG",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Finished:
    code: int | None  # None if it was stopped because it took too long.
    output: str
    seconds: float


def environment() -> dict[str, str]:
    kept = {name: os.environ[name] for name in _ENVIRONMENT if name in os.environ}
    return kept | {
        "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "PYTHONUTF8": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1", "NO_COLOR": "1", "CI": "1",
    }  # fmt: skip


def find_program(name: str, away_from: Path | None = None) -> Path | None:
    """Look on PATH only. A program inside the working folder is never picked up by name."""
    for place in os.environ.get("PATH", "").split(os.pathsep):
        if not place or not os.path.isabs(place):
            continue
        found = shutil.which(os.path.join(place, name))
        if found and not (away_from and inside(os.path.realpath(found), away_from)):
            return Path(found)
    return None


def stop_tree(pid: int) -> None:
    """Stop a program that SAM started, and everything it started."""
    try:
        parent = psutil.Process(pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.Error:
        return
    for process in family:
        try:
            process.kill()
        except psutil.Error:
            continue
    psutil.wait_procs(family, timeout=5)


def run_program(
    ctx: Context, argv: Sequence[str], cwd: Path, timeout_s: float, *, typed: str = ""
) -> Finished:
    """Run until the end, a timeout, or a stop by the user. Returns the end of the output.

    `typed` goes to its input, for a short text that should not stand on the command line.
    """
    if not os.path.isabs(argv[0]):
        raise PCControlError("The program must be a full path.")
    started = time.monotonic()
    process = subprocess.Popen(  # noqa: S603  # nosec B603
        list(argv),
        cwd=cwd,
        env=environment(),
        stdin=subprocess.PIPE if typed else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    kept = bytearray()

    def read() -> None:
        if process.stdout is not None:
            while block := process.stdout.read1(65_536):
                kept.extend(block)
                del kept[:-MAX_OUTPUT]

    reader = threading.Thread(target=read, name="sam-command-output", daemon=True)
    reader.start()
    if process.stdin is not None:
        with contextlib.suppress(OSError), process.stdin as pipe:  # It may have ended already.
            pipe.write(typed.encode("utf-8"))
    code: int | None = None
    try:
        while True:
            try:
                code = process.wait(0.1)
                break
            except subprocess.TimeoutExpired:
                if ctx.is_cancelled():
                    raise CancelledError("I stopped the command, as you asked.") from None
                if time.monotonic() - started > timeout_s:
                    break
    finally:
        if process.poll() is None:
            stop_tree(process.pid)
        reader.join(3)
    text = redact_text(bytes(kept).decode("utf-8", "replace").replace("\r\n", "\n"))
    return Finished(code, text.strip(), time.monotonic() - started)
