"""Coordinates microphone, speaker, and speech engines for SAM.

Rules enforced here:
- Creating the manager opens no device and loads no model.
- One operation at a time, and only one speech model in memory at a time.
- A model is loaded only if enough RAM is free.
- Audio and text are never logged or written to disk.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psutil

from sam.voice.audio import Microphone, Speaker
from sam.voice.errors import (
    AudioDeviceError,
    VoiceBusyError,
    VoiceInputError,
    VoiceMemoryError,
    VoiceModelMissingError,
)
from sam.voice.interfaces import (
    AudioClip,
    AudioInput,
    AudioOutput,
    SpeechModel,
    SpeechToText,
    TextToSpeech,
    Transcript,
)

logger = logging.getLogger("sam.voice")

MAX_SPEECH_CHARS = 5_000
_POLL_S = 0.02
_SPEAKER_GRACE_S = 3.0


def _available_ram_mb() -> float:
    return psutil.virtual_memory().available / (1024 * 1024)


def _never() -> bool:
    return False


class VoiceManager:
    """Push-to-talk speech input and stoppable speech output."""

    def __init__(
        self,
        *,
        stt: SpeechToText,
        tts: TextToSpeech,
        microphone: AudioInput | None = None,
        speaker: AudioOutput | None = None,
        available_ram_mb: Callable[[], float] = _available_ram_mb,
    ) -> None:
        self.stt = stt
        self.tts = tts
        self.microphone: AudioInput = microphone or Microphone()
        self.speaker: AudioOutput = speaker or Speaker()
        self._available_ram_mb = available_ram_mb
        self._busy = threading.Lock()
        self._state = "idle"
        self._stop_speaking = threading.Event()

    @property
    def state(self) -> str:
        """`idle`, `loading`, `recording`, `transcribing`, or `speaking`."""
        return self._state

    def _begin(self, state: str) -> None:
        if not self._busy.acquire(blocking=False):
            raise VoiceBusyError(f"Voice is busy ({self._state}); try again when it finishes.")
        self._state = state

    def _end(self) -> None:
        self._state = "idle"
        self._busy.release()

    @contextmanager
    def _operation(self, state: str) -> Iterator[None]:
        self._begin(state)
        try:
            yield
        finally:
            self._end()

    def _load(self, engine: SpeechModel) -> None:
        """Load `engine` after unloading the other one and checking free RAM."""
        if engine.is_loaded:
            return
        missing = engine.missing()
        if missing:
            raise VoiceModelMissingError(
                f"'{engine.model_name}' is not ready. Missing: {', '.join(missing)}. "
                "SAM never downloads models itself; see docs/V4_VOICE_DESIGN.md."
            )
        other = self.tts if engine is self.stt else self.stt
        if other.is_loaded:
            other.unload()
        free = self._available_ram_mb()
        if free < engine.required_ram_mb:
            raise VoiceMemoryError(
                f"Not enough free memory for '{engine.model_name}': it needs about "
                f"{engine.required_ram_mb} MB and {free:.0f} MB is free. "
                "Close some apps and try again."
            )
        started = time.perf_counter()
        engine.load()
        logger.info(
            "Voice model loaded: %s in %.2f s.", engine.model_name, time.perf_counter() - started
        )

    # Listening

    def prepare_listening(self) -> None:
        """Load the speech-to-text model, so problems show up before anyone speaks."""
        with self._operation("loading"):
            self._load(self.stt)

    def start_recording(self) -> None:
        """Open the microphone. Only ever called for an explicit user action."""
        self._begin("recording")
        try:
            self.microphone.start()
        except BaseException:
            self._end()
            raise
        logger.info("Microphone on.")

    def recording_active(self) -> bool:
        """Return False at the length limit; raise if the microphone failed."""
        if self._state != "recording":
            return False
        try:
            self.microphone.check()
        except AudioDeviceError:
            self.cancel_recording()
            raise
        return not self.microphone.is_full

    def stop_recording(self) -> AudioClip:
        """Close the microphone and return what was captured."""
        if self._state != "recording":
            raise AudioDeviceError("The microphone is not recording.")
        try:
            clip = self.microphone.stop()
        finally:
            self.cancel_recording()
        logger.info("Microphone off: %.1f s captured.", clip.duration_s)
        return clip

    def cancel_recording(self) -> None:
        """Close the microphone and drop the audio. Safe to call at any time."""
        try:
            self.microphone.cancel()
        finally:
            if self._state == "recording":
                self._end()

    def transcribe(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        with self._operation("transcribing"):
            self._load(self.stt)
            result = self.stt.transcribe(clip, language=language)
        logger.info(
            "Speech recognized: language=%s audio=%.1f s took=%.2f s.",
            result.language,
            result.audio_seconds,
            result.elapsed_seconds,
        )
        return result

    # Speaking

    def speak(self, text: str, *, should_stop: Callable[[], bool] = _never) -> bool:
        """Speak `text`; return False if it was stopped early.

        The next piece is generated while the current one plays, so `should_stop` and
        `stop_speaking()` take effect at once even while the model is working.
        """
        cleaned = " ".join(text.split())
        if not cleaned:
            raise VoiceInputError("There is no text to speak.")
        if len(cleaned) > MAX_SPEECH_CHARS:
            raise VoiceInputError(f"Text is too long to speak (limit {MAX_SPEECH_CHARS}).")
        with self._operation("speaking"):
            self._stop_speaking.clear()
            self._load(self.tts)
            return self._play_all(cleaned, should_stop)

    def _play_all(self, text: str, should_stop: Callable[[], bool]) -> bool:
        pieces: queue.Queue[AudioClip | BaseException | None] = queue.Queue(maxsize=2)
        quit_worker = threading.Event()

        def put(item: AudioClip | BaseException | None) -> bool:
            while not quit_worker.is_set():
                try:
                    pieces.put(item, timeout=_POLL_S)
                    return True
                except queue.Full:
                    continue
            return False

        def generate() -> None:
            try:
                for piece in self.tts.synthesize(text):
                    if not put(piece):
                        return
                put(None)
            except BaseException as exc:  # Handed to the caller's thread below.
                put(exc)

        def stopped() -> bool:
            return self._stop_speaking.is_set() or should_stop()

        worker = threading.Thread(target=generate, name="sam-voice-tts", daemon=True)
        worker.start()
        try:
            while not stopped():
                try:
                    piece = pieces.get(timeout=_POLL_S)
                except queue.Empty:
                    continue
                if piece is None:
                    return True
                if isinstance(piece, BaseException):
                    raise piece
                self.speaker.play(piece)
                deadline = time.monotonic() + piece.duration_s + _SPEAKER_GRACE_S
                while self.speaker.is_playing:
                    if stopped():
                        return False
                    if time.monotonic() > deadline:
                        raise AudioDeviceError("The speaker stopped responding.")
                    time.sleep(_POLL_S)
            return False
        finally:
            quit_worker.set()
            self.speaker.stop()
            worker.join()  # The model must be idle before anything may unload it.

    def stop_speaking(self) -> None:
        """Stop speech from any thread."""
        self._stop_speaking.set()

    # Lifecycle

    def status(self) -> dict[str, Any]:
        """Report readiness without opening devices or loading models."""
        report: dict[str, Any] = {"ok": True, "state": self._state}
        for name, engine in (("speech_to_text", self.stt), ("text_to_speech", self.tts)):
            missing = engine.missing()
            report[name] = {
                "model": engine.model_name,
                "ready": not missing,
                "missing": missing,
                "loaded": engine.is_loaded,
                "required_ram_mb": engine.required_ram_mb,
            }
        report["microphone_on"] = self.microphone.is_recording
        return report

    def close(self) -> None:
        """Turn the microphone off, stop speech, and free all models."""
        self.stop_speaking()
        self.cancel_recording()
        with self._busy:  # Wait for a running operation to let go of its model.
            self.speaker.stop()
            self.stt.unload()
            self.tts.unload()
