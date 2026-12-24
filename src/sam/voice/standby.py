"""Wake-word standby: one microphone stream, from "Hey Samriddhi" to a finished command.

Microphone rules enforced here:
- `mute()` and `stop()` close the microphone at once, from any thread, and nothing can
  open it again until `unmute()`. One lock covers both the check and the opening.
- The microphone is closed while SAM is thinking or speaking, so she cannot wake herself.
- Standby holds at most two seconds of audio in RAM and forgets it continuously.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass

from sam.voice.activation import ActivationController, ActivationState
from sam.voice.errors import AudioDeviceError, VoiceBusyError, VoiceError
from sam.voice.interfaces import BYTES_PER_SAMPLE, AudioClip, Transcript, WakeDetector, WakeEvent
from sam.voice.manager import VoiceManager

logger = logging.getLogger("sam.voice")

_READ_S = 0.5
_PREROLL_S = 0.5  # Keeps the first word when a command follows the phrase without a pause.
# Measured with 4 voices: the phrase ends at most 0.11 s after it is reported, and the
# shortest command that follows without a pause ends at least 0.30 s after it.
_PHRASE_TAIL_S = 0.2
_SPEECH_CHECK_S = 0.3
_RETRY_DELAYS_S = (1.0, 2.0, 5.0, 10.0, 30.0)
_NO_SIGNAL_S = 3.0


@dataclass(frozen=True, slots=True)
class StandbySettings:
    sample_rate: int = 16_000
    start_timeout_s: float = 5.0
    end_silence_s: float = 1.2
    max_command_s: float = 20.0
    return_to_standby: bool = True
    language: str | None = None


class StandbySession:
    """Runs until `stop()`. `reply` turns a transcript into text to speak, or None."""

    def __init__(
        self,
        manager: VoiceManager,
        detector: WakeDetector,
        controller: ActivationController,
        settings: StandbySettings,
        *,
        reply: Callable[[Transcript], str | None],
        on_problem: Callable[[str], None] = lambda _message: None,
        guard: Callable[[], AbstractContextManager[object]] = nullcontext,
    ) -> None:
        self.manager = manager
        self.detector = detector
        self.controller = controller
        self.settings = settings
        self._reply = reply
        self._on_problem = on_problem
        self._guard = guard  # Held while running; raises if another session is active.
        self._gate = threading.RLock()
        self._muted = False
        self._stopped = False
        self._cancelled = threading.Event()
        self._wake_up = threading.Condition()
        self._silent_s = 0.0
        self._warned_silent = False
        self._recent = bytearray()
        self._failures = 0

    # Controls, safe from any thread

    @property
    def muted(self) -> bool:
        return self._muted

    def mute(self) -> None:
        """Close the microphone now and keep it closed until `unmute()`."""
        with self._gate:
            if self._stopped:
                return
            self._muted = True
            self._cancelled.set()  # A command from before the mute must not run after it.
            self.manager.cancel_recording()
            self.controller.try_to(ActivationState.MUTED, announce=False)
        self.controller.announce()  # Outside the gate: a slow listener must not hold it.
        self.manager.stop_speaking()
        self._notify()

    def unmute(self) -> None:
        with self._gate:
            self._muted = False
        self._notify()

    def cancel(self) -> None:
        """Drop the current command or reply and return to standby."""
        if self.controller.state is not ActivationState.STANDBY:
            self._cancelled.set()

    def stop(self) -> None:
        """End the session for good. The microphone is closed when this returns."""
        with self._gate:
            self._stopped = True
            self.manager.cancel_recording()
        self.manager.stop_speaking()
        self._notify()

    def _notify(self) -> None:
        with self._wake_up:
            self._wake_up.notify_all()

    def _blocked(self) -> bool:
        return self._muted or self._stopped

    def _interrupted(self) -> bool:
        return self._blocked() or self._cancelled.is_set()

    # Session

    def run(self) -> None:
        """Listen for wake phrases until stopped. Always leaves the microphone closed."""
        with self._guard():
            self._run()

    def _run(self) -> None:
        # Outside `try`: if voice is busy, the cleanup below would end someone else's recording.
        self.manager.load_wake_detector(self.detector)
        try:
            while not self._stopped:
                if self._muted:
                    self._forget()
                    self.controller.try_to(ActivationState.MUTED)
                    with self._wake_up:
                        self._wake_up.wait_for(lambda: self._stopped or not self._muted)
                    continue
                try:
                    if self._standby():
                        self._command()
                        if not self.settings.return_to_standby:
                            return
                except AudioDeviceError as exc:
                    self.manager.cancel_recording()
                    if self._interrupted():  # Closed on purpose, not a fault.
                        continue
                    self.controller.try_to(ActivationState.ERROR)
                    if self._failures >= len(_RETRY_DELAYS_S):
                        raise
                    delay = _RETRY_DELAYS_S[self._failures]
                    self._failures += 1
                    self._on_problem(f"{exc} Trying again in {delay:g} s.")
                    with self._wake_up:
                        self._wake_up.wait_for(self._blocked, delay)
        finally:
            self.stop()
            self.controller.try_to(ActivationState.DISABLED)
            self.manager.release_models()
            self.detector.unload()

    def _standby(self) -> bool:
        """Wait for a wake phrase. True leaves the microphone open for the command."""
        with self._gate:
            if self._blocked():
                return False
            self.manager.start_recording(rolling=True)
            if not self.controller.try_to(ActivationState.STANDBY, announce=False):
                self.manager.cancel_recording()
                return False
            # Only now: a late cancel of the last command must not drop the next one.
            self._cancelled.clear()
        self.controller.announce()
        self._forget()
        self._silent_s = 0.0
        keep = self._bytes(_PREROLL_S)
        while not self._blocked():
            pcm = self.manager.read_audio(_READ_S)
            if not pcm:
                continue
            self._failures = 0
            self._check_signal(pcm)
            phrase = self.detector.process(pcm)
            self._recent += pcm
            del self._recent[:-keep]
            if phrase and self.controller.accept(
                WakeEvent(phrase, time.monotonic(), self.detector.model_name)
            ):
                logger.info("Wake phrase heard: %s.", phrase)
                return True
        return False

    def _forget(self) -> None:
        self._recent = bytearray()
        self.detector.reset()

    def _check_signal(self, pcm: bytes) -> None:
        """Warn when only digital silence arrives, as with a microphone muted in Windows."""
        if any(pcm):
            self._silent_s = 0.0
            return
        self._silent_s += len(pcm) / self._bytes(1.0)
        if self._silent_s >= _NO_SIGNAL_S and not self._warned_silent:
            self._warned_silent = True
            self._on_problem(
                "The microphone delivers no sound at all. It may be muted in Windows or by a "
                "switch or key on the computer."
            )

    def _command(self) -> None:
        try:
            clip = self._capture()
            with self._gate:
                self.manager.cancel_recording()  # Closed before thinking or speaking.
            if clip is None or not self.controller.try_to(ActivationState.PROCESSING):
                return
            transcript = self.manager.transcribe(clip, language=self.settings.language)
            if transcript.is_empty or self._interrupted():
                return
            answer = self._reply(transcript)
            if (
                answer
                and not self._interrupted()
                and self.controller.try_to(ActivationState.SPEAKING)
            ):
                try:
                    self.manager.speak(answer, should_stop=self._interrupted)
                except AudioDeviceError as exc:  # The speaker, so the microphone is fine.
                    self._on_problem(str(exc))
        except (AudioDeviceError, VoiceBusyError):
            raise
        except VoiceError as exc:  # For example low memory: say so, keep standby alive.
            self._on_problem(str(exc))
        finally:
            with self._gate:
                self.manager.cancel_recording()
            self._forget()
            self.manager.release_models()
            self.controller.try_to(ActivationState.RETURNING)

    def _capture(self) -> AudioClip | None:
        """Record until the speaker pauses. None if nobody spoke or it was interrupted."""
        if not self.controller.try_to(ActivationState.LISTENING):
            return None
        # Loading takes about a second, so it happens while the user is speaking.
        loader = _Loader(self.manager.prepare_recognition)
        audio = self._recent
        checked = 0
        tail = len(audio) / self._bytes(1.0) + _PHRASE_TAIL_S
        limit = self._bytes(self.settings.max_command_s)
        try:
            while not self._interrupted():
                audio += self.manager.read_audio(_READ_S)
                if loader.done and len(audio) - checked >= self._bytes(_SPEECH_CHECK_S):
                    loader.result()
                    checked = len(audio)
                    clip = AudioClip(bytes(audio), self.settings.sample_rate)
                    # Speech that ends right away is only the end of the wake phrase.
                    spans = [s for s in self.manager.find_speech(clip) if s[1] > tail]
                    if not spans:
                        if clip.duration_s >= self.settings.start_timeout_s + _PREROLL_S:
                            return None
                    elif clip.duration_s - spans[-1][1] >= self.settings.end_silence_s:
                        return self._cut(clip, spans[0][0])
                if len(audio) >= limit:
                    loader.result()
                    return AudioClip(bytes(audio[:limit]), self.settings.sample_rate)
            return None
        finally:
            loader.wait()

    def _cut(self, clip: AudioClip, start_s: float) -> AudioClip:
        return AudioClip(clip.pcm[self._bytes(max(0.0, start_s - 0.2)) :], clip.sample_rate)

    def _bytes(self, seconds: float) -> int:
        return int(seconds * self.settings.sample_rate) * BYTES_PER_SAMPLE


class _Loader:
    """Loads a model on a short-lived thread and hands any error back."""

    def __init__(self, load: Callable[[], None]) -> None:
        self._error: Exception | None = None
        self._load = load
        self._thread = threading.Thread(target=self._run, name="sam-voice-load", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._load()
        except Exception as exc:  # Raised again by result().
            self._error = exc

    @property
    def done(self) -> bool:
        return not self._thread.is_alive()

    def wait(self) -> None:
        self._thread.join()

    def result(self) -> None:
        self.wait()
        if self._error is not None:
            raise self._error
