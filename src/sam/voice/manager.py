"""Coordinates microphone, speaker, and speech engines for SAM.

Rules enforced here:
- Creating the manager opens no device and loads no model.
- One operation at a time, and only one speech model in memory at a time. Exceptions: the
  small wake-word model, and both speech models during a conversation if RAM is plentiful.
- A model is loaded only if enough RAM is free.
- Audio and text are never logged or written to disk.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable, Iterator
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
    SpeechListener,
    SpeechModel,
    SpeechToText,
    TextToSpeech,
    Transcript,
    WakeDetector,
)
from sam.voice.numeric import load_numpy

logger = logging.getLogger("sam.voice")

MAX_SPEECH_CHARS = 5_000
_POLL_S = 0.02
_SPEAKER_GRACE_S = 3.0
_SPARE_RAM_MB = 1_000  # Stays free for other programs when both speech models are kept.


def _available_ram_mb() -> float:
    return psutil.virtual_memory().available / (1024 * 1024)


def _never() -> bool:
    return False


def _ignore(*_args: object) -> None:
    return None


def _with_pause(clips: Iterator[AudioClip], pause_s: float) -> Iterator[AudioClip]:
    """Add silence to the end of the last clip."""
    last: AudioClip | None = None
    for clip in clips:
        if last is not None:
            yield last
        last = clip
    if last is not None:
        silence = bytes(2 * int(max(0.0, pause_s) * last.sample_rate))
        yield AudioClip(last.pcm + silence, last.sample_rate) if silence else last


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
        self._recording_end = threading.Lock()
        self._models = threading.RLock()
        self._state = "idle"
        self._stop_speaking = threading.Event()
        self._recording: object | None = None  # Identifies the recording in progress.
        self.speech_listener: SpeechListener | None = None
        self.keep_both_loaded = False  # Saves about a second per turn in a conversation.
        self.saves_memory = False  # Never keeps both, however much memory is free.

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
        with self._models:
            if engine.is_loaded:
                return
            self._check_files(engine)
            if engine in (self.stt, self.tts):
                other = self.tts if engine is self.stt else self.stt
                if other.is_loaded and not self._room_for_both(engine):
                    other.unload()
            self._load_if_ram_allows(engine)

    def _room_for_both(self, engine: SpeechModel) -> bool:
        needed = engine.required_ram_mb + _SPARE_RAM_MB
        wanted = self.keep_both_loaded and not self.saves_memory
        return wanted and self._available_ram_mb() >= needed

    def _check_files(self, engine: SpeechModel) -> None:
        missing = engine.missing()
        if missing:
            raise VoiceModelMissingError(
                f"'{engine.model_name}' is not ready. Missing: {', '.join(missing)}. "
                "SAM never downloads models itself; see docs/V4_VOICE_DESIGN.md, or "
                "docs/V5_WAKE_WORD_DESIGN.md for the wake word."
            )

    def _load_if_ram_allows(self, engine: SpeechModel) -> None:
        free = self._available_ram_mb()
        if free < engine.required_ram_mb:
            raise VoiceMemoryError(
                f"Not enough free memory for '{engine.model_name}': it needs about "
                f"{engine.required_ram_mb} MB and {free:.0f} MB is free. "
                "Close some apps and try again."
            )
        started = time.perf_counter()
        load_numpy()
        engine.load()
        logger.info(
            "Voice model loaded: %s in %.2f s.", engine.model_name, time.perf_counter() - started
        )

    # Listening

    def prepare_listening(self) -> None:
        """Load the speech-to-text model, so problems show up before anyone speaks."""
        with self._operation("loading"):
            self._load(self.stt)

    def start_recording(self, *, rolling: bool = False) -> None:
        """Open the microphone. Only ever called for an explicit user action.

        `rolling` is for standby: only the newest seconds are kept, for `read_audio()`.
        """
        self._begin("recording")
        this = self._recording = object()
        try:
            self.microphone.start(rolling=rolling)
        except BaseException:
            self.cancel_recording()
            raise
        if self._recording is not this:  # Cancelled while the microphone was opening.
            self.microphone.cancel()
            raise AudioDeviceError("The microphone was closed while it was opening.")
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

    def read_audio(self, timeout_s: float) -> bytes:
        """Take the newest audio out of memory. Raises once the microphone is closed."""
        pcm = self.microphone.read(timeout_s)
        if not pcm and not self.recording_active():
            raise AudioDeviceError("The microphone is closed.")
        return pcm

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
            with self._recording_end:  # Mute and the session may both get here at once.
                if self._recording is not None:
                    self._recording = None
                    self._end()

    # Wake-word standby

    def load_wake_detector(self, detector: WakeDetector) -> None:
        with self._operation("loading"):
            self._load(detector)

    def prepare_recognition(self) -> None:
        """Load the speech-to-text model while the microphone stays open."""
        self._load(self.stt)

    def prepare_speech(self) -> None:
        """Load the voice early if there is room for both models. Never drops the other one."""
        with self._models:
            if not self.tts.is_loaded and not self.tts.missing() and self._room_for_both(self.tts):
                self._load(self.tts)

    def transcribe_early(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        """Recognize what was said so far while the microphone stays open."""
        with self._models:  # Nothing may unload the model meanwhile.
            self._load(self.stt)
            return self._transcribe(clip, language)

    def find_speech(self, clip: AudioClip) -> list[tuple[float, float]]:
        """Return the start and end, in seconds, of each stretch of speech."""
        return self.stt.find_speech(clip)

    def load_model(self, *, listening: bool) -> None:
        """Load one speech model because the user wants it in memory."""
        with self._operation("loading"):
            self._load(self.stt if listening else self.tts)

    def free_model(self, *, listening: bool) -> bool:
        """Free one speech model. Returns False, and does nothing, while voice is at work."""
        # During a spoken conversation the next step would find voice busy and end it.
        if self.keep_both_loaded or not self._busy.acquire(blocking=False):
            return False
        try:
            with self._models:
                (self.stt if listening else self.tts).unload()
            return True
        finally:
            self._busy.release()

    def release_models(self) -> None:
        """Free the large speech models; standby does not need them."""
        with self._busy, self._models:
            self.stt.unload()
            self.tts.unload()

    def transcribe(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        with self._operation("transcribing"):
            self._load(self.stt)
            return self._transcribe(clip, language)

    def _transcribe(self, clip: AudioClip, language: str | None) -> Transcript:
        result = self.stt.transcribe(clip, language=language)
        logger.info(
            "Speech recognized: language=%s audio=%.1f s took=%.2f s.",
            result.language,
            result.audio_seconds,
            result.elapsed_seconds,
        )
        return result

    # Interruptions: the microphone may be open while SAM speaks

    def open_for_interruption(self) -> None:
        """Open the microphone during speech. `cancel_recording()` closes it as always."""
        self.microphone.start(rolling=True)
        logger.info("Microphone on for interruptions.")

    def hear_interruption(self) -> bytes:
        """Take the newest audio without waiting; empty once the microphone is closed."""
        if not self.microphone.is_recording:
            return b""
        self.microphone.check()
        return self.microphone.read(0)

    def continue_recording(self) -> None:
        """Go on listening with the microphone that was open during speech."""
        self._begin("recording")
        self._recording = object()
        if not self.microphone.is_recording:
            self.cancel_recording()
            raise AudioDeviceError("The microphone is closed.")

    # Speaking

    def speak(self, text: str, *, should_stop: Callable[[], bool] = _never) -> bool:
        """Speak `text`; return False if it was stopped early.

        `should_stop` and `stop_speaking()` take effect at once, even while the model works.
        """
        cleaned = " ".join(text.split())
        if not cleaned:
            raise VoiceInputError("There is no text to speak.")
        if len(cleaned) > MAX_SPEECH_CHARS:
            raise VoiceInputError(f"Text is too long to speak (limit {MAX_SPEECH_CHARS}).")
        return self.speak_pieces([cleaned], should_stop=should_stop, strict=True)

    def speak_pieces(
        self,
        texts: Iterable[str],
        *,
        should_stop: Callable[[], bool] = _never,
        on_start: Callable[[], bool] = lambda: True,
        on_clip: Callable[[str, AudioClip], None] = _ignore,
        on_stop: Callable[[], None] = _ignore,
        strict: bool = False,
        pace: float = 1.0,
        pause_s: float = 0.0,
    ) -> bool:
        """Speak texts as they arrive; return False if stopped early.

        The next piece is generated while the current one plays. `on_start` runs once before
        the first clip and may refuse. `on_clip` runs right after a clip started, with the
        text it belongs to. `on_stop` must make `texts` end soon.
        A text that cannot be pronounced is skipped unless `strict`.
        `pace` changes the speed a little, and `pause_s` adds silence after each text.
        """
        with self._operation("speaking"):
            self._stop_speaking.clear()
            complete = False
            try:
                self._load(self.tts)
                complete = self._play_all(
                    texts, should_stop, on_start, on_clip, on_stop, strict, pace, pause_s
                )
            finally:
                if not complete:
                    on_stop()
            return complete

    def _play_all(
        self,
        texts: Iterable[str],
        should_stop: Callable[[], bool],
        on_start: Callable[[], bool],
        on_clip: Callable[[str, AudioClip], None],
        on_stop: Callable[[], None],
        strict: bool,
        pace: float,
        pause_s: float,
    ) -> bool:
        pieces: queue.Queue[tuple[str, AudioClip] | BaseException | None] = queue.Queue(maxsize=2)
        quit_worker = threading.Event()
        complete = started = False

        def put(item: tuple[str, AudioClip] | BaseException | None) -> bool:
            while not quit_worker.is_set():
                try:
                    pieces.put(item, timeout=_POLL_S)
                    return True
                except queue.Full:
                    continue
            return False

        def generate() -> None:
            try:
                for text in texts:
                    try:
                        normal = pace == 1.0
                        clips = self.tts.synthesize(text) if normal else self.tts.synthesize(
                            text, pace=pace
                        )
                        for clip in _with_pause(clips, pause_s):
                            if not put((text, clip)):
                                return
                    except VoiceInputError:
                        if strict:
                            raise
                        logger.warning("One sentence could not be pronounced and was skipped.")
                    if quit_worker.is_set():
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
                    complete = True
                    return True
                if isinstance(piece, BaseException):
                    raise piece
                text, clip = piece
                if not started:
                    started = True
                    if not on_start():
                        return False
                self.speaker.play(clip)
                self._tell_listener(lambda listener, clip=clip: listener.speaking(clip))
                on_clip(text, clip)
                deadline = time.monotonic() + clip.duration_s + _SPEAKER_GRACE_S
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
            if started:
                self._tell_listener(lambda listener: listener.silent(complete=complete))
            if not complete:
                on_stop()  # Before waiting: the worker may be waiting for the next text.
            worker.join()  # The model must be idle before anything may unload it.

    def _tell_listener(self, what: Callable[..., None]) -> None:
        """A fault in the listener must not interrupt SAM's voice."""
        if self.speech_listener is None:
            return
        try:
            what(self.speech_listener)
        except Exception as exc:
            logger.warning("The speech listener failed (%s).", type(exc).__name__)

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
        with self._busy, self._models:  # Wait until a running operation lets go of its model.
            self.speaker.stop()
            self.stt.unload()
            self.tts.unload()
