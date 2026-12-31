"""Run a local language model in a private `llama-server` process that SAM owns.

The program and the model file are put there by the user; SAM never downloads them. The
process listens on this computer only, needs a random key that changes every time, may not
use the network, and ends together with SAM, even if SAM crashes.
"""

from __future__ import annotations

import logging
import os
import secrets
import socket

# Fixed program path and arguments, no shell.
import subprocess  # nosec B404
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from sam.conversation.errors import ModelUnavailableError
from sam.conversation.interfaces import Cancellation, GenerationLimits, Message
from sam.conversation.local_server import LocalServerModel

logger = logging.getLogger("sam.conversation")

SERVER_DIR = "llama-server"
_PROGRAM = "llama-server.exe" if sys.platform == "win32" else "llama-server"
_POLL_S = 0.1
_START_LIMIT_S = 120.0
_STOP_WAIT_S = 5.0
_EXTRA_MB = 900  # Conversation memory (4k-8k tokens) and work space next to the model file.
_NO_LIMIT = 10**9
_IMAGE_TOKENS = 1120  # The usual 280 are too few to read a screen.


def no_gpu() -> float | None:
    """Free graphics memory in MB, or None without a usable graphics card."""
    return None


class ManagedServerModel:
    """Starts the server on first use and stops it after `keep_loaded_s` without use."""

    is_local = True

    def __init__(
        self,
        name: str,
        models_dir: Path,
        *,
        context_tokens: int = 4096,
        keep_loaded_s: float = 300.0,
        free_gpu_mb: Callable[[], float | None] = no_gpu,
        free_ram_mb: Callable[[], float] = lambda: _NO_LIMIT,
        paused: str = "",
        command: Sequence[str] = (),
        sees: bool = False,
    ) -> None:
        self.name = name
        self._paused = paused  # Why this model may not be used now, for example gaming mode.
        models_dir = models_dir.resolve()  # The process runs in another folder.
        self.program = models_dir / SERVER_DIR / _PROGRAM
        self.model_file = models_dir / f"{name}.gguf"
        # The part that turns a picture into something the model understands.
        self.picture_file = models_dir / f"{name}.mmproj.gguf" if sees else None
        self._context_tokens = context_tokens
        self._keep_loaded_s = keep_loaded_s
        self._free_gpu_mb = free_gpu_mb
        self._free_ram_mb = free_ram_mb
        self._command = list(command)  # Tests put a small stand-in here.
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._job: Any = None
        self._client: LocalServerModel | None = None
        self._users = 0
        self._timer: threading.Timer | None = None
        self.on_gpu: bool | None = None

    # State

    def missing(self) -> list[str]:
        files = [self.model_file] if self._command else [self.program, self.model_file]
        files += [self.picture_file] if self.picture_file else []
        return [f"{path.parent.name}/{path.name}" for path in files if not path.is_file()]

    @property
    def is_loaded(self) -> bool:
        process = self._process
        return process is not None and process.poll() is None

    def can_start(self) -> bool:
        """Whether it is allowed and installed. It may still need more free memory."""
        return not self._paused and not self.missing()

    def fits_after(self, others: Sequence[Any]) -> bool:
        """Whether there is room for it once these loaded models are gone."""
        gpu = self._free_gpu_mb()
        free = self._free_ram_mb() if gpu is None else gpu
        # Only what surely comes back: the model itself, and only in the same kind of memory.
        there = [o for o in others if bool(getattr(o, "on_gpu", None)) == (gpu is not None)]
        return free + sum(o.required_mb - _EXTRA_MB for o in there) >= self.required_mb

    @property
    def in_use(self) -> bool:
        """True while it answers or is being asked."""
        return self._users > 0

    @property
    def process_id(self) -> int | None:
        return self._process.pid if self._process is not None and self.is_loaded else None

    @property
    def required_mb(self) -> int:
        files = [f for f in (self.model_file, self.picture_file) if f and f.is_file()]
        return sum(file.stat().st_size for file in files) // 2**20 + _EXTRA_MB

    def problem(self) -> str | None:
        if self._paused:
            return self._paused
        if missing := self.missing():
            return f"The AI model '{self.name}' is not installed. Missing: {', '.join(missing)}."
        return None if self.is_loaded else self._memory_problem()[0]

    def _memory_problem(self) -> tuple[str | None, bool]:
        """Return why it does not fit, and whether the graphics card would be used."""
        gpu = self._free_gpu_mb()
        kind = "main" if gpu is None else "graphics"
        free = self._free_ram_mb() if gpu is None else gpu
        if free >= self.required_mb:
            return None, gpu is not None
        return (
            f"Not enough free {kind} memory for '{self.name}': it needs about "
            f"{self.required_mb} MB and {free:.0f} MB is free."
        ), gpu is not None

    # Use

    @property
    def stays_loaded(self) -> bool:
        """False if it is freed right after each answer, so loading it early is useless."""
        return self._keep_loaded_s > 0

    def prepare(self) -> None:
        """Start the process, which then loads the model by itself."""
        if not self.stays_loaded:
            return
        try:
            self._enter()
        except ModelUnavailableError:
            return  # The real request reports it.
        self._leave()

    def stream(
        self, messages: Sequence[Message], limits: GenerationLimits, cancelled: Cancellation
    ) -> Iterator[str]:
        client = self._enter()
        try:
            if self._wait_until_ready(client, cancelled):
                yield from client.stream(messages, limits, cancelled)
        finally:
            self._leave()

    def _enter(self) -> LocalServerModel:
        """Make sure the process runs, and keep it from being stopped as unused."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if self._client is None or not self.is_loaded:
                self._stop()
                self._client = self._start()
            self._users += 1
            return self._client

    def _leave(self) -> None:
        with self._lock:
            self._users -= 1
            if self._users == 0 and self._process is not None:
                self._timer = threading.Timer(self._keep_loaded_s, self._stop_if_unused)
                self._timer.daemon = True
                self._timer.start()

    def _start(self) -> LocalServerModel:
        if self._paused:
            raise ModelUnavailableError(self._paused)
        if missing := self.missing():
            raise ModelUnavailableError(
                f"The AI model '{self.name}' is not installed. Missing: {', '.join(missing)}. "
                "See docs/V6_CONVERSATION_DESIGN.md."
            )
        problem, self.on_gpu = self._memory_problem()
        if problem:
            raise ModelUnavailableError(problem)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        key = secrets.token_urlsafe(32)
        # In the environment, because other programs can read a command line.
        environment = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "HF_"))}
        environment["LLAMA_API_KEY"] = key
        try:
            self._process = subprocess.Popen(  # noqa: S603  # nosec B603
                [*(self._command or [str(self.program)]), *self._arguments(port)],
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,  # Its messages could repeat the conversation.
                stderr=subprocess.DEVNULL,
                cwd=self.model_file.parent,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise ModelUnavailableError(
                f"The AI model program could not be started ({type(exc).__name__})."
            ) from None
        self._job = _end_with_this_process(self._process)
        logger.info("Starting model '%s' (graphics card: %s).", self.name, self.on_gpu)
        return LocalServerModel(
            f"http://127.0.0.1:{port}", self.name, key=key, extra={"cache_prompt": True}
        )

    def _arguments(self, port: int) -> list[str]:
        layers = "all" if self.on_gpu else "0"
        return [
            *("--model", str(self.model_file), "--alias", self.name),
            *("--host", "127.0.0.1", "--port", str(port)),
            *("--ctx-size", str(self._context_tokens), "--parallel", "1"),
            *("--gpu-layers", layers, "--cache-ram", "0"),
            *("--reasoning", "off", "--cors-origins", "localhost"),
            *("--offline", "--no-ui", "--no-slots", "--log-disable"),
            *(
                ("--mmproj", str(self.picture_file), "--image-max-tokens", str(_IMAGE_TOKENS),
                 "--batch-size", "2048", "--ubatch-size", "2048")
                if self.picture_file else ()
            ),
        ]  # fmt: skip

    def _wait_until_ready(self, client: LocalServerModel, cancelled: Cancellation) -> bool:
        """Wait for the model to load. False if cancelled; the loading then goes on."""
        started = time.monotonic()
        while not cancelled:
            if not self.is_loaded:
                raise ModelUnavailableError(f"The AI model '{self.name}' stopped while starting.")
            if client.problem() is None:
                return True
            if time.monotonic() - started > _START_LIMIT_S:
                self.unload()
                raise ModelUnavailableError(f"The AI model '{self.name}' took too long to load.")
            time.sleep(_POLL_S)
        return False

    # End

    def _stop_if_unused(self) -> None:
        with self._lock:
            if self._users == 0:
                self._stop()

    def release(self) -> bool:
        """Free it unless it is at work. Returns whether it is out of memory now."""
        with self._lock:
            if self._users:
                return False
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._stop()
            return True

    def unload(self) -> None:
        """End the process, which frees all of its memory."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._stop()

    def _stop(self) -> None:
        process, self._process, self._client = self._process, None, None
        if process is None:
            return
        process.kill()  # It holds no data worth saving.
        try:
            process.wait(_STOP_WAIT_S)
        except subprocess.TimeoutExpired:
            logger.warning("The process of model '%s' did not end.", self.name)
        if self._job is not None:
            self._job.close()
            self._job = None
        logger.info("Model '%s' stopped.", self.name)


class _Job:
    """A Windows job object: when its last handle closes, Windows ends its processes."""

    _KILL_ON_CLOSE, _PROCESS_MEMORY, _EXTENDED_LIMITS = 0x2000, 0x100, 9

    def __init__(self, process_handle: int, memory_mb: int = 0) -> None:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("Basic", Basic),
                ("IoCounters", ctypes.c_uint64 * 6),
                ("Memory", ctypes.c_size_t * 4),
            ]

        self._api = ctypes.WinDLL("kernel32", use_last_error=True)
        self._api.CreateJobObjectW.restype = wintypes.HANDLE
        self._api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self._api.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ]
        self._api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._api.CloseHandle.argtypes = [wintypes.HANDLE]
        limits = Extended()
        limits.Basic.LimitFlags = self._KILL_ON_CLOSE
        if memory_mb:
            limits.Basic.LimitFlags |= self._PROCESS_MEMORY
            limits.Memory[0] = memory_mb * 2**20
        self._handle = self._api.CreateJobObjectW(None, None)
        self.works = bool(
            self._handle
            and self._api.SetInformationJobObject(
                self._handle, self._EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            and self._api.AssignProcessToJobObject(self._handle, process_handle)
        )

    def close(self) -> None:
        if self._handle:
            self._api.CloseHandle(self._handle)
            self._handle = None


def _end_with_this_process(process: subprocess.Popen[bytes], memory_mb: int = 0) -> _Job | None:
    if sys.platform != "win32":
        return None
    job = _Job(int(process._handle), memory_mb)  # type: ignore[attr-defined]
    if not job.works:
        logger.warning("A helper process could not be tied to SAM; it is stopped on exit.")
    return job
