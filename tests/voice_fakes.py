"""Fake audio system and speech engines, so tests need no hardware, models, or network."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

from sam.voice.interfaces import AudioClip, Transcript

SPOKEN = "PRIVATE_SPOKEN_WORDS"


QUIET = b"\x01\x00" * 1_600  # Each block is 0.1 s at 16 kHz.
SPEECH = b"\x09\x00" * 1_600
WAKE = b"\x07\x00" * 1_600
NO_SIGNAL = bytes(3_200)


def clip(seconds: float = 1.0, rate: int = 16_000) -> AudioClip:
    return AudioClip(b"\x01\x00" * int(seconds * rate), rate)


class FakeEngine:
    def __init__(self, name: str, *, text: str = SPOKEN, pieces: int = 2) -> None:
        self.model_name = name
        self.required_ram_mb = 500
        self.is_loaded = False
        self.gaps: list[str] = []
        self.loads = 0
        self.languages: list[str | None] = []
        self.text = text
        self.pieces = pieces
        self.piece_seconds = 0.01
        self.error: Exception | None = None
        self.hold: threading.Event | None = None
        self.entered = threading.Event()
        self.on_load: Callable[[], None] = lambda: None

    def missing(self) -> list[str]:
        return self.gaps

    def load(self) -> None:
        self.on_load()
        self.loads += 1
        self.is_loaded = True

    def unload(self) -> None:
        self.is_loaded = False

    def _run(self) -> None:
        self.entered.set()
        if self.hold is not None:
            self.hold.wait(5)
        if self.error is not None:
            raise self.error

    def transcribe(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        self._run()
        self.languages.append(language)
        return Transcript(self.text, language or "hi", 0.9, clip.duration_s, 0.1, self.model_name)

    def find_speech(self, clip: AudioClip) -> list[tuple[float, float]]:
        """Report every 0.1 s block made of `SPEECH` as speech."""
        size = len(SPEECH)
        blocks = [clip.pcm[i : i + size] for i in range(0, len(clip.pcm), size)]
        return [(i / 10, i / 10 + 0.1) for i, block in enumerate(blocks) if block == SPEECH]

    def synthesize(self, text: str) -> Iterator[AudioClip]:
        for _ in range(self.pieces):
            self._run()
            yield clip(self.piece_seconds)


class FakeDetector:
    """Hears a phrase in every `WAKE` block."""

    model_name = "fake-wake"
    required_ram_mb = 10

    def __init__(self, phrase_id: str = "sam") -> None:
        self.phrase_id = phrase_id
        self.is_loaded = False
        self.gaps: list[str] = []
        self.resets = 0
        self.error: Exception | None = None

    def missing(self) -> list[str]:
        return self.gaps

    def load(self) -> None:
        self.is_loaded = True

    def unload(self) -> None:
        self.is_loaded = False

    def reset(self) -> None:
        self.resets += 1

    def process(self, pcm: bytes) -> str | None:
        if self.error:
            raise self.error
        return self.phrase_id if WAKE in pcm else None


class ScriptedMicrophone:
    """Delivers blocks in order, runs functions found between them, then stays quiet."""

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.is_recording = False
        self.is_full = False
        self.opened = 0
        self.after_script: Callable[[], None] = lambda: None
        self.open_errors: list[Exception] = []

    def start(self, *, rolling: bool = False) -> None:
        assert rolling
        assert not self.is_recording
        if self.open_errors:
            raise self.open_errors.pop(0)
        self.is_recording = True
        self.opened += 1

    def read(self, timeout_s: float) -> bytes:
        time.sleep(0.001)
        while self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                self.cancel()
                raise item
            if isinstance(item, bytes):
                return item if self.is_recording else b""
            item()
        self.after_script()
        return QUIET if self.is_recording else b""

    def check(self) -> None:
        pass

    def stop(self) -> AudioClip:
        self.is_recording = False
        return clip()

    def cancel(self) -> None:
        self.is_recording = False


class FakeSpeaker:
    def __init__(self) -> None:
        self.played: list[AudioClip] = []
        self.stops = 0
        self.stuck = False
        self._until = 0.0

    @property
    def is_playing(self) -> bool:
        return self.stuck or time.monotonic() < self._until

    def play(self, clip: AudioClip) -> None:
        self.played.append(clip)
        self._until = time.monotonic() + clip.duration_s

    def stop(self) -> None:
        self.stops += 1
        self.stuck = False
        self._until = 0.0


class PortAudioError(Exception):
    pass


class CallbackStop(Exception):
    pass


class FakeSoundDevice:
    """The small part of `sounddevice` that SAM uses. Audio is delivered by the test."""

    PortAudioError = PortAudioError
    CallbackStop = CallbackStop

    def __init__(self) -> None:
        self.default = SimpleNamespace(hostapi=0)
        self.devices = [
            {"name": "Mic Array", "max_input_channels": 2, "max_output_channels": 0},
            {"name": "Speakers", "max_input_channels": 0, "max_output_channels": 2},
            {"name": "USB Mic", "max_input_channels": 1, "max_output_channels": 0},
        ]
        self.streams: list[Any] = []
        self.open_error: Exception | None = None
        self.start_error: Exception | None = None

    @property
    def open_streams(self) -> list[Any]:
        return [s for s in self.streams if not s.closed]

    def query_hostapis(self, _index: int) -> dict[str, Any]:
        return {
            "devices": list(range(len(self.devices))),
            "default_input_device": 0,
            "default_output_device": 1,
        }

    def query_devices(self, index: int) -> dict[str, Any]:
        return self.devices[index]

    def _open(self, **kwargs: Any) -> Any:
        if self.open_error:
            raise self.open_error
        stream = _FakeStream(self, kwargs)
        self.streams.append(stream)
        return stream

    RawInputStream = _open
    RawOutputStream = _open


class _FakeStream:
    def __init__(self, sd: FakeSoundDevice, kwargs: dict[str, Any]) -> None:
        self.kwargs = kwargs
        self.callback = kwargs["callback"]
        self.active = False
        self.closed = False
        self._sd = sd

    def start(self) -> None:
        if self._sd.start_error:
            raise self._sd.start_error
        self.active = True

    def abort(self, ignore_errors: bool = True) -> None:
        self.active = False

    def close(self, ignore_errors: bool = True) -> None:
        self.active = False
        self.closed = True

    def deliver(self, data: bytes) -> None:
        self.callback(data, len(data) // 2, None, None)

    def pull(self, size: int) -> bytes:
        out = bytearray(size)
        try:
            self.callback(memoryview(out), size // 2, None, None)
        except CallbackStop:
            self.active = False
        return bytes(out)
