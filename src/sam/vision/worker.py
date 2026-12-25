"""Runs SAM's helper process for pictures, PDFs, windows, and the camera.

Pictures and PDFs can be made to attack the program that opens them. So they are opened in a
process of their own, with a memory limit, which SAM ends after each job, on a timeout, and when
the user stops it. The text handling comes with Windows; nothing is installed or sent anywhere.
"""

from __future__ import annotations

import base64
import binascii
import json
import os

# Fixed program from System32 and a fixed script, no shell.
import subprocess  # nosec B404
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from queue import Empty, Queue
from types import TracebackType
from typing import Any

import psutil

from sam.conversation.managed_server import _end_with_this_process
from sam.pc_control.errors import CancelledError, PCControlError, UncertainError
from sam.pc_control.process import environment

MAX_PIXELS = 60_000_000
MAX_ANSWER = 80_000_000  # Characters
_MEMORY_MB = 1_500
_NEEDED_MB = 300
_SCRIPT = Path(__file__).with_name("worker.ps1")

Answer = dict[str, Any]
Job = Callable[..., list[Answer]]

# What the codes of the helper mean. Anything else is a fault of the file.
_PROBLEMS = {
    "too_big": "The picture is too big for me.",
    "no_language": "Windows has no text recognition installed.",
    "locked": "The document is protected with a password.",
    "gone": "That part of the window is gone.",
    "changed": "That part of the window has changed, so I did nothing.",
    "cannot_press": "That can't be pressed.",
    "cannot_fill": "I can't write into that.",
    "0x8007052B": "The document is protected with a password.",
    "0x80070490": "The camera is not connected.",
    "0xC00DABE0": "The camera is not connected.",
    "0x80070005": "Windows does not allow it. For the camera, look at Settings, Privacy, Camera.",
    "0xC00D3704": "Another program is using the camera.",
    "0x80070020": "Another program is using the camera.",
    "0xC00D3EA2": "The camera was disconnected.",
    "0x8007000E": "There is not enough memory for this.",
    "0x80040201": "The window is gone.",
    "0x80131509": "The window does not allow that right now.",
}
_UNREADABLE = "I can't open it. It is damaged, or of a kind that I don't know."


def _program() -> list[str]:
    system = Path(os.environ["SYSTEMROOT"], "System32", "WindowsPowerShell", "v1.0")
    script = _SCRIPT.read_text(encoding="utf-8")
    return [str(system / "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script]


class Worker:
    """One helper process. Leaving the `with` block ends it, which releases everything."""

    def __init__(self, job: Mapping[str, Any], *, keep_open: bool = False) -> None:
        if psutil.virtual_memory().available < _NEEDED_MB * 2**20:
            raise PCControlError("There is too little free memory now. Close something first.")
        self._keep_open = keep_open
        self._answers: Queue[str | None] = Queue()
        self._process = subprocess.Popen(  # noqa: S603  # nosec B603
            _program(),
            env=environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # Errors could repeat private text.
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self._limits = _end_with_this_process(self._process, memory_mb=_MEMORY_MB)
        threading.Thread(target=self._listen, name="sam-vision-answers", daemon=True).start()
        self._first = json.dumps(dict(job)).encode() + b"\n"

    def __enter__(self) -> Worker:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait(5)
        for pipe in (self._process.stdin, self._process.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    continue
        if self._limits is not None:
            self._limits.close()

    def start(self, data: bytes = b"") -> None:
        threading.Thread(
            target=self._write, args=(self._first + data,), name="sam-vision-data", daemon=True
        ).start()

    def say(self, line: str) -> None:
        self._write(line.encode() + b"\n")

    def _write(self, data: bytes) -> None:
        pipe = self._process.stdin
        try:
            if pipe is not None:
                pipe.write(data)
                pipe.flush()
                if not self._keep_open:
                    pipe.close()
        except (OSError, ValueError):
            return  # The process ended. `next_answer` reports it.

    def _listen(self) -> None:
        pipe, total = self._process.stdout, 0
        try:
            while pipe is not None and (line := pipe.readline(MAX_ANSWER)):
                total += len(line)
                if total > MAX_ANSWER:
                    break
                self._answers.put(line.decode("utf-8", "replace"))
        except (OSError, ValueError):
            pass
        self._answers.put(None)

    def next_answer(
        self, timeout_s: float, is_cancelled: Callable[[], bool] = lambda: False
    ) -> Answer | None:
        """Wait for one answer. None at the end. Raises if the job failed or took too long."""
        end = time.monotonic() + timeout_s
        while True:
            if is_cancelled():
                raise CancelledError("Stopped, as you asked.")
            try:
                line = self._answers.get(timeout=0.05)
                break
            except Empty:
                if time.monotonic() > end:
                    raise PCControlError("It took too long, so I stopped.") from None
        if line is None:
            return None
        try:
            answer = json.loads(line)
        except ValueError:
            raise PCControlError(_UNREADABLE) from None
        if not isinstance(answer, dict):
            raise PCControlError(_UNREADABLE)
        if "problem" in answer:
            raise PCControlError(_PROBLEMS.get(str(answer["problem"]), _UNREADABLE))
        return answer


def run_job(
    job: Mapping[str, Any],
    data: bytes = b"",
    *,
    timeout_s: float = 30.0,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> list[Answer]:
    """Do one job in a new process, and return its answers."""
    answers: list[Answer] = []
    end = time.monotonic() + timeout_s
    try:
        with Worker({"max_pixels": MAX_PIXELS} | dict(job)) as worker:
            worker.start(data)
            while (answer := worker.next_answer(end - time.monotonic(), is_cancelled)) is not None:
                answers.append(answer)
    except PCControlError as exc:
        if any("started" in answer for answer in answers):  # Pressed, but it never came back.
            raise UncertainError(
                "I did it, but the window did not answer. Please look what happened."
            ) from exc
        raise
    except OSError as exc:
        raise PCControlError("The helper for pictures could not be started.") from exc
    if not answers:
        raise PCControlError("The picture needed too much memory, or the helper was stopped.")
    return answers


def decoded(answer: Answer) -> bytes:
    """The picture in an answer of the helper."""
    try:
        return base64.b64decode(answer.get("jpeg", ""), validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise PCControlError(_UNREADABLE) from None
