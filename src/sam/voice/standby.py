"""Wake-word standby: one microphone stream, from "Hey Samriddhi" to a whole conversation.

Microphone rules enforced here:
- `mute()` and `stop()` close the microphone at once, from any thread, and nothing can
  open it again until `unmute()`. One lock covers both the check and the opening.
- A `MutingAnswer` does the same by voice. The microphone is closed before its first word, and
  stays closed even if speaking fails. A `PausingAnswer` only ends the conversation.
- Recognition starts in the first pause, while the microphone still waits for the user to go
  on. After that it is closed while SAM is thinking. While she speaks it is open only if
  interruptions are allowed; that is its own state, so the user can always see it.
- After an answer SAM listens for `follow_up_s` without a wake phrase, then stands by.
- Standby holds at most two seconds of audio in RAM and forgets it continuously.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace

from sam.voice.activation import ActivationController, ActivationState
from sam.voice.barge_in import BargeIn
from sam.voice.errors import AudioDeviceError, VoiceBusyError, VoiceError
from sam.voice.interfaces import (
    BYTES_PER_SAMPLE,
    AudioClip,
    MutingAnswer,
    PausingAnswer,
    SpokenAnswer,
    Transcript,
    WakeDetector,
    WakeEvent,
)
from sam.voice.manager import VoiceManager

logger = logging.getLogger("sam.voice")

_READ_S = 0.5
_PREROLL_S = 0.5  # Keeps the first word when a command follows the phrase without a pause.
# Measured with 4 voices: the phrase ends at most 0.11 s after it is reported, and the
# shortest command that follows without a pause ends at least 0.30 s after it.
_PHRASE_TAIL_S = 0.2
_ECHO_TAIL_S = 0.15  # A sound this early after an answer is SAM's own voice fading out.
_SPEECH_CHECK_S = 0.1
# Recognition starts at a pause this long and is thrown away if the user goes on speaking.
_EARLY_S = 0.3
_SAME_SPEECH_S = 0.1  # The end of the same speech is not found at exactly the same place.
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
    follow_up_s: float = 0.0  # Listen this long for a follow-up; 0 returns to standby.
    unfinished_wait_s: float = 3.0  # Wait this long after a sentence that stops midway.
    barge_in: str = "off"  # `off`, `wake_word`, or `speech`; see `barge_in.py`.
    speak: bool = True  # False: the answer is only shown, by whoever made it.


class StandbySession:
    """Runs until `stop()`. `reply` turns a transcript into an answer to speak, or None."""

    def __init__(
        self,
        manager: VoiceManager,
        detector: WakeDetector,
        controller: ActivationController,
        settings: StandbySettings,
        *,
        reply: Callable[[Transcript], str | SpokenAnswer | None],
        on_problem: Callable[[str], None] = lambda _message: None,
        is_unfinished: Callable[[str], bool] = lambda _text: False,
        guard: Callable[[], AbstractContextManager[object]] = nullcontext,
        on_pause: Callable[[], None] = lambda: None,
    ) -> None:
        self.manager = manager
        self.detector = detector
        self.controller = controller
        self.settings = settings
        self._reply = reply
        self._on_problem = on_problem
        self._is_unfinished = is_unfinished
        self._on_pause = on_pause  # A message may be over soon. Must return at once.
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
        self._voice_loader: _Loader | None = None
        self._answering: SpokenAnswer | None = None  # The answer that is being produced now.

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
        self._stop_answer()
        self._notify()

    def unmute(self) -> None:
        with self._gate:
            self._muted = False
        self._notify()

    def cancel(self) -> None:
        """Drop the current command or reply and return to standby."""
        if self.controller.state is not ActivationState.STANDBY:
            self._cancelled.set()
            self._stop_answer()

    def stop(self) -> None:
        """End the session for good. The microphone is closed when this returns."""
        with self._gate:
            self._stopped = True
            self.manager.cancel_recording()
        self._stop_answer()
        self._notify()

    def _stop_answer(self) -> None:
        self.manager.stop_speaking()
        if (answer := self._answering) is not None:
            answer.cancel()  # Also ends the wait for a slow model.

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
            # Before opening, so that a failure is not taken for a cancel and retried at once.
            self._cancelled.clear()
            self.manager.start_recording(rolling=True)
            if not self.controller.try_to(ActivationState.STANDBY, announce=False):
                self.manager.cancel_recording()
                return False
            # And after: a late cancel of the last command must not drop the next one.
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

    # Conversation

    def _command(self) -> None:
        """Hear, answer, and go on listening until the user has nothing more to say."""
        self.manager.keep_both_loaded = True
        try:
            listening: _Listening | None = _Listening(
                self._recent,
                self.settings.start_timeout_s,
                self._seconds(self._recent) + _PHRASE_TAIL_S,
            )
            if not self.controller.try_to(ActivationState.LISTENING):
                return
            first = True
            while listening is not None:
                heard = self._hear(listening)
                if heard is None:
                    if first and not self._interrupted():
                        self._on_problem("Nothing was heard after the wake phrase.")
                    return
                first = False
                listening = self._listen_on(self._answer(heard))
        except (AudioDeviceError, VoiceBusyError):
            raise
        except VoiceError as exc:  # For example low memory: say so, keep standby alive.
            self._on_problem(str(exc))
        finally:
            with self._gate:
                self.manager.cancel_recording()
            self._forget()
            if self._voice_loader is not None:
                self._voice_loader.wait()  # Or it could load the voice after the release.
                self._voice_loader = None
            self.manager.keep_both_loaded = False
            self.manager.release_models()
            self.controller.try_to(ActivationState.RETURNING)

    def _hear(self, listening: _Listening) -> Transcript | None:
        """Record and recognize one message, waiting once more if it stops in the middle."""
        heard = self._recognize(listening)
        if heard is None or not self._is_unfinished(heard.text):
            return heard
        if not self._open(ActivationState.LISTENING):
            return None
        rest = self._recognize(_Listening(bytearray(), self.settings.unfinished_wait_s, 0.0))
        if rest is None:  # Nothing more came, so answer what there is.
            going_on = not self._interrupted()
            if going_on and self.controller.state is not ActivationState.PROCESSING:
                going_on = self.controller.try_to(ActivationState.PROCESSING)
            return heard if going_on else None
        return replace(
            rest,
            text=f"{heard.text.rstrip(' .…,')} {rest.text}",
            audio_seconds=heard.audio_seconds + rest.audio_seconds,
            elapsed_seconds=heard.elapsed_seconds + rest.elapsed_seconds,
        )

    def _recognize(self, listening: _Listening) -> Transcript | None:
        captured = self._capture(listening)
        if captured is None:
            return None
        if self._interrupted() or not self.controller.try_to(ActivationState.PROCESSING):
            if isinstance(captured, _EarlyResult):
                captured.wait()
            return None
        if isinstance(captured, _EarlyResult):
            transcript = captured.result()
        else:
            transcript = self.manager.transcribe(captured, language=self.settings.language)
        return None if transcript.is_empty or self._interrupted() else transcript

    def _open(self, state: ActivationState) -> bool:
        """Open the microphone and enter `state` in one step, unless muted or cancelled."""
        with self._gate:
            if self._interrupted():
                return False
            if state is ActivationState.INTERRUPTIBLE:
                self.manager.open_for_interruption()
            elif self.manager.microphone.is_recording:
                self.manager.continue_recording()
            else:
                self.manager.start_recording(rolling=True)
            if not self.controller.try_to(state, announce=False):
                self.manager.cancel_recording()
                return False
        self.controller.announce()
        return True

    def _answer(self, heard: Transcript) -> BargeIn | None:
        """Speak the answer. Returns the interruption if the user spoke over it."""
        answer = self._reply(heard)
        del heard
        if not answer:
            return None
        muting, pausing = isinstance(answer, MutingAnswer), isinstance(answer, PausingAnswer)
        spoken = _FixedAnswer(answer) if isinstance(answer, str) else answer
        self._answering = spoken
        if self._interrupted():  # In case that came before the line above.
            spoken.cancel()
        started: list[str] = []
        complete = False
        barge_in: BargeIn | None = None
        interrupted = False

        def should_stop() -> bool:
            nonlocal barge_in, interrupted
            if self._interrupted():
                return True
            if barge_in is not None:
                try:
                    interrupted = barge_in.hear(self.manager.hear_interruption())
                except AudioDeviceError as exc:  # Finish the answer without listening.
                    self._on_problem(str(exc))
                    barge_in = None
            return interrupted

        def on_clip(text: str, clip: AudioClip) -> None:
            if not started or started[-1] is not text:
                started.append(text)
            if barge_in is not None:
                barge_in.playing(clip)

        def on_start() -> bool:
            """The first words are ready: only now is the microphone opened again."""
            nonlocal barge_in
            if self.settings.barge_in != "off" and not (muting or pausing):
                try:
                    if self._open(ActivationState.INTERRUPTIBLE):
                        barge_in = BargeIn(
                            self.settings.barge_in,
                            sample_rate=self.settings.sample_rate,
                            detector=self.detector,
                            find_speech=self.manager.find_speech,
                        )
                except AudioDeviceError as exc:
                    self._on_problem(str(exc))
            return barge_in is not None or self.controller.try_to(ActivationState.SPEAKING)

        try:
            if not self.settings.speak:
                started.extend(spoken.sentences())
                complete = not self._interrupted()
                return None
            complete = self.manager.speak_pieces(
                spoken.sentences(),
                should_stop=should_stop,
                on_start=on_start,
                on_clip=on_clip,
                on_stop=spoken.cancel,
                pace=getattr(spoken, "pace", 1.0),
                pause_s=getattr(spoken, "pause_s", 0.0),
            )
        except AudioDeviceError as exc:  # The speaker, so the microphone is fine.
            self._on_problem(str(exc))
        finally:
            self._answering = None
            if muting and not self._muted:
                self.mute()
            if pausing:
                self._cancelled.set()  # Back to standby, without waiting for a follow-up.
            spoken.close(started, complete=complete)
        return barge_in if interrupted else None

    def _listen_on(self, interruption: BargeIn | None) -> _Listening | None:
        """Decide how to go on after an answer, with the microphone open again, or stop."""
        if interruption is None and self.settings.follow_up_s <= 0:
            return None
        if not self._open(ActivationState.LISTENING):
            return None
        if interruption is None:
            self.manager.microphone.read(0)  # Forget the end of SAM's own voice.
            return _Listening(bytearray(), self.settings.follow_up_s, _ECHO_TAIL_S)
        audio = interruption.start_of_speech()
        by_phrase = self.settings.barge_in == "wake_word"
        skip = self._seconds(audio) + _PHRASE_TAIL_S if by_phrase else 0.0
        return _Listening(audio, self.settings.start_timeout_s, skip)

    def _capture(self, listening: _Listening) -> AudioClip | _EarlyResult | None:
        """Record until the speaker pauses, and close the microphone.

        None if nobody spoke or it was interrupted.
        Returns the recognition that was started during the pause if it covers everything.
        """
        # Loading takes about a second, so it happens while the user is speaking.
        loader = _Loader(self.manager.prepare_recognition)
        audio = listening.audio
        wait_s = self._seconds(audio) + listening.start_timeout_s
        checked = 0
        limit = self._bytes(self.settings.max_command_s)
        early: _EarlyResult | None = None
        used = False
        try:
            while not self._interrupted():
                audio += self.manager.read_audio(_READ_S)
                if loader.done and len(audio) - checked >= self._bytes(_SPEECH_CHECK_S):
                    loader.result()
                    if self._voice_loader is None and self.settings.speak:
                        # A failure shows up when SAM speaks.
                        self._voice_loader = _Loader(self.manager.prepare_speech)
                    checked = len(audio)
                    clip = AudioClip(bytes(audio), self.settings.sample_rate)
                    # Speech that ends right away is only the end of the wake phrase.
                    spans = [s for s in self.manager.find_speech(clip) if s[1] > listening.skip_s]
                    if not spans:
                        if clip.duration_s >= wait_s:
                            return None
                    else:
                        start, end = spans[0][0], spans[-1][1]
                        silence = clip.duration_s - end
                        if early is not None and early.covers(start, end):
                            if silence >= self.settings.end_silence_s:
                                used = True
                                return early
                        elif silence >= self.settings.end_silence_s:
                            return self._cut(clip, start)
                        elif silence >= _EARLY_S and (early is None or early.done):
                            part, language = self._cut(clip, start), self.settings.language
                            early = _EarlyResult(self.manager, part, language, start, end)
                            self._on_pause()
                if len(audio) >= limit:
                    loader.result()
                    return AudioClip(bytes(audio[:limit]), self.settings.sample_rate)
            return None
        finally:
            audio.clear()  # The voice is not kept while SAM thinks and speaks.
            with self._gate:
                self.manager.cancel_recording()  # Closed before waiting for any model.
            loader.wait()
            if early is not None and not used:
                early.wait()  # Its model must be idle before anything else happens.

    def _cut(self, clip: AudioClip, start_s: float) -> AudioClip:
        return AudioClip(clip.pcm[self._bytes(max(0.0, start_s - 0.2)) :], clip.sample_rate)

    def _bytes(self, seconds: float) -> int:
        return int(seconds * self.settings.sample_rate) * BYTES_PER_SAMPLE

    def _seconds(self, audio: bytearray) -> float:
        return len(audio) / self._bytes(1.0)


@dataclass(slots=True)
class _Listening:
    """How to record the next message."""

    audio: bytearray  # What was recorded already.
    start_timeout_s: float
    skip_s: float  # Speech that ends before this is not part of the message.


class _FixedAnswer:
    """A text that is complete from the start."""

    def __init__(self, text: str) -> None:
        self._text = text

    def sentences(self) -> Iterator[str]:
        yield self._text

    def cancel(self) -> None:
        pass

    def close(self, spoken: Sequence[str], *, complete: bool) -> None:
        pass


class _EarlyResult:
    """Recognition that runs while the microphone waits for the user to go on."""

    def __init__(
        self,
        manager: VoiceManager,
        clip: AudioClip,
        language: str | None,
        start_s: float,
        end_s: float,
    ) -> None:
        self._start_s, self._end_s = start_s, end_s
        self._transcript: list[Transcript] = []

        def run() -> None:
            self._transcript.append(manager.transcribe_early(clip, language=language))

        self._work = _Loader(run)

    def covers(self, start_s: float, end_s: float) -> bool:
        """True if the speech is still the same, so nothing was said since."""
        return (
            abs(start_s - self._start_s) <= _SAME_SPEECH_S
            and end_s <= self._end_s + _SAME_SPEECH_S
        )

    @property
    def done(self) -> bool:
        return self._work.done

    def wait(self) -> None:
        self._work.wait()

    def result(self) -> Transcript:
        """Hand the text over, once. Nothing of it is kept here."""
        self._work.result()
        return self._transcript.pop()


class _Loader:
    """Runs slow model work on a short-lived thread and hands any error back."""

    def __init__(self, load: Callable[[], None]) -> None:
        self._error: Exception | None = None
        self._load = load
        self._thread = threading.Thread(target=self._run, name="sam-voice-load", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        # Not kept: it may hold a recording, which must be gone as soon as the work is done.
        load, self._load = self._load, lambda: None
        try:
            load()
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
