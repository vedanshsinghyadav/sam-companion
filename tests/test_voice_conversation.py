"""V6.2, V6.5, and V6.9: turns, unfinished sentences, follow-ups, and interruptions."""

from __future__ import annotations

import gc
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sam.conversation.intents import is_unfinished
from sam.voice import create_standby
from sam.voice.activation import ActivationState
from sam.voice.audio import Speaker
from sam.voice.barge_in import BargeIn
from sam.voice.errors import AudioDeviceError, VoiceBackendError, VoiceInputError
from sam.voice.interfaces import AudioClip, MutingAnswer, PausingAnswer, Transcript
from sam.voice.manager import VoiceManager
from sam.voice.standby import StandbySession, StandbySettings
from test_voice_standby import COMMAND, Rig
from voice_fakes import (
    QUIET,
    SPEECH,
    WAKE,
    FakeDetector,
    FakeEngine,
    FakeSoundDevice,
    FakeSpeaker,
    PortAudioError,
    ScriptedMicrophone,
)

S = ActivationState
TALK = [*[QUIET] * 3, *[SPEECH] * 5, *[QUIET] * 14]  # A message without a wake phrase.


class Answer:
    """An answer that arrives sentence by sentence and records how it ended."""

    def __init__(self, *texts: str, wait: bool = False) -> None:
        self.texts = texts
        self.cancelled = threading.Event()
        self.wait = wait  # After the texts, more would come: only `cancel` ends it.
        self.closed: list[tuple[list[str], bool]] = []

    def sentences(self) -> Iterator[str]:
        yield from self.texts
        if self.wait:
            assert self.cancelled.wait(5)

    def cancel(self) -> None:
        self.cancelled.set()

    def close(self, spoken: Sequence[str], *, complete: bool) -> None:
        self.closed.append((list(spoken), complete))


class Talk(Rig):
    """A rig whose transcripts and answers are scripted."""

    def __init__(self, script: list[Any], texts: list[str], answers: list[Any], **s: Any) -> None:
        super().__init__(script, **s)
        old = self.session
        self.session = StandbySession(
            self.manager, self.detector, self.controller, old.settings,
            reply=self._answer_next, on_problem=self.problems.append, is_unfinished=is_unfinished,
        )
        self.texts, self.answers = texts, answers
        recognize = self.stt.transcribe

        def transcribe(clip: AudioClip, *, language: str | None = None) -> Any:
            self.stt.text = self.texts.pop(0) if self.texts else ""
            return recognize(clip, language=language)

        self.stt.transcribe = transcribe  # type: ignore[method-assign]
        self.until = lambda: self.states[-1:] == [S.STANDBY] and len(self.states) > 1

    def _answer_next(self, heard: Any) -> Any:
        self._reply(heard)
        return self.answers.pop(0) if self.answers else None


# Turns


def test_a_follow_up_needs_no_wake_phrase() -> None:
    rig = Talk([*COMMAND, *[QUIET] * 8, *TALK], ["one", "two"], ["a", "b"], follow_up_s=1.0).run()
    assert rig.heard == ["one", "two"]
    assert rig.states == [
        S.STANDBY, S.WAKE_DETECTED,
        S.LISTENING, S.PROCESSING, S.SPEAKING,
        S.LISTENING, S.PROCESSING, S.SPEAKING,
        S.LISTENING, S.RETURNING, S.STANDBY, S.DISABLED,
    ]  # fmt: skip
    assert rig.problems == [], "silence after an answer is normal"


def test_a_sentence_that_stops_midway_is_continued() -> None:
    script = [*COMMAND, *[QUIET] * 8, *TALK]
    rig = Talk(script, ["Explain Python and", "Java."], ["ok"]).run()
    assert rig.heard == ["Explain Python and Java."]
    assert rig.states.count(S.SPEAKING) == 1, "one message gets one answer"


def test_an_unfinished_sentence_is_answered_if_nothing_follows() -> None:
    rig = Talk([*COMMAND], ["Explain Python and"], ["ok"], unfinished_wait_s=0.5).run()
    assert rig.heard == ["Explain Python and"]
    assert len(rig.speaker.played) == 2


class Hearing:
    """Recognition that runs in steps. It "hears" the number of `SPEECH` blocks it was given."""

    def __init__(self, rig: Rig) -> None:
        self.calls: list[tuple[int, bool]] = []  # Speech blocks, and if the microphone was on.
        self.running = 0
        self.hold = threading.Event()
        self.hold.set()
        self.entered = threading.Event()
        self.error: Exception | None = None
        self._rig = rig
        rig.stt.transcribe = self  # type: ignore[method-assign, assignment]

    def __call__(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        assert self.running == 0, "the model does one thing at a time"
        assert self._rig.stt.is_loaded
        self.running += 1
        blocks = round(clip.pcm.count(SPEECH[:2]) / (len(SPEECH) // 2))
        self.calls.append((blocks, self._rig.mic.is_recording))
        self.entered.set()
        self.hold.wait(5)
        self.running -= 1
        if self.error is not None:
            raise self.error
        return Transcript(f"{blocks} blocks", "en", 0.9, clip.duration_s, 0.1, "steps")


def _pause(seconds: float = 0.05) -> None:
    time.sleep(seconds)


def test_recognition_starts_during_the_pause() -> None:
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4, _pause])
    hearing = Hearing(rig)
    rig.run()
    assert hearing.calls == [(6, True)], "once, and before the pause was over"
    assert rig.heard == ["6 blocks"]


def test_going_on_after_a_short_pause_drops_the_early_result() -> None:
    first = [*[SPEECH] * 6, *[QUIET] * 5, _pause]
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *first, *[SPEECH] * 4, *[QUIET] * 5, _pause])
    hearing = Hearing(rig)
    pauses: list[bool] = []
    rig.session._on_pause = lambda: pauses.append(rig.mic.is_recording)
    rig.run()
    assert pauses == [True, True], "told at every pause, while still listening"
    assert hearing.calls == [(6, True), (10, True)]
    assert rig.heard == ["10 blocks"], "one message, complete"


def test_speech_during_a_slow_early_recognition_is_not_lost() -> None:
    script = [QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4]
    rig = Rig(script)
    hearing = Hearing(rig)
    hearing.hold.clear()
    rig.mic.script += [lambda: hearing.entered.wait(5), *[SPEECH] * 4, *[QUIET] * 15]
    threading.Timer(0.5, hearing.hold.set).start()
    rig.run()
    assert [blocks for blocks, _ in hearing.calls] == [6, 10]
    assert rig.heard == ["10 blocks"]


@pytest.mark.parametrize("key", ["cancel", "mute", "stop"])
def test_keys_during_an_early_recognition_drop_it(key: str) -> None:
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4])
    hearing = Hearing(rig)
    hearing.hold.clear()
    closed: list[bool] = []

    def press() -> None:
        assert hearing.entered.wait(5)
        getattr(rig.session, key)()
        if key != "cancel":
            closed.append(not rig.mic.is_recording)
        threading.Timer(0.1, hearing.hold.set).start()
        if key == "mute":
            threading.Timer(0.3, rig.session.stop).start()

    rig.mic.script.append(press)
    rig.run()
    assert rig.heard == []
    assert rig.problems == []
    assert closed == ([] if key == "cancel" else [True])
    assert hearing.running == 0


def test_cancelling_an_early_recognition_closes_the_microphone_first() -> None:
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4])
    hearing = Hearing(rig)
    hearing.hold.clear()
    seen: list[bool] = []

    def look() -> None:
        seen.append(rig.mic.is_recording)
        hearing.hold.set()

    def press() -> None:
        assert hearing.entered.wait(5)
        rig.session.cancel()
        threading.Timer(0.3, look).start()

    rig.mic.script.append(press)
    rig.run()
    assert seen == [False]


def test_nothing_of_a_recording_outlives_its_recognition() -> None:
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4, _pause])
    hearing = Hearing(rig)
    alive: list[str] = []

    def look() -> None:
        for thing in gc.get_objects():
            if isinstance(thing, AudioClip) and SPEECH[:2] in thing.pcm:
                alive.append("recording")
            if type(thing).__name__ == "_EarlyResult":
                alive.append("early result")

    rig.on_reply = look
    gc.collect()
    gc.disable()  # Otherwise it would sometimes tidy up in time by chance.
    try:
        rig.run()
    finally:
        gc.enable()
    assert hearing.calls == [(6, True)]
    assert rig.heard == ["6 blocks"]
    assert alive == []


def test_a_failed_early_recognition_is_explained_once() -> None:
    rig = Rig([QUIET, WAKE, *[QUIET] * 5, _pause, *[SPEECH] * 6, *[QUIET] * 4, _pause])
    hearing = Hearing(rig)
    hearing.error = VoiceBackendError("Speech recognition failed.")
    rig.run()
    assert rig.heard == []
    assert rig.problems == ["Speech recognition failed."]
    assert rig.states[-2:] == [S.STANDBY, S.DISABLED]


def test_the_voice_is_ready_before_the_answer() -> None:
    rig = Rig([*COMMAND], free_mb=8_000)
    loaded: list[bool] = []
    rig.on_reply = lambda: loaded.append(rig.tts.is_loaded)
    rig.run()
    assert loaded == [True]


def test_silence_after_the_phrase_is_explained() -> None:
    rig = Talk([WAKE], [], [], start_timeout_s=1.0).run()
    assert rig.problems == ["Nothing was heard after the wake phrase."]


def test_both_speech_models_stay_loaded_only_with_enough_memory() -> None:
    for free_mb, loads in ((8_000, 1), (1_400, 2)):
        script = [*COMMAND, *[QUIET] * 8, *TALK]
        rig = Talk(script, ["one", "two"], ["a", "b"], follow_up_s=1.0, free_mb=free_mb).run()
        assert rig.heard == ["one", "two"]
        assert rig.tts.loads == loads
        assert not rig.manager.keep_both_loaded


def test_a_growing_answer_is_spoken_and_closed() -> None:
    answer = Answer("One.", "Two.")
    rig = Talk([*COMMAND], ["hi"], [answer]).run()
    assert len(rig.speaker.played) == 4
    assert answer.closed == [(["One.", "Two."], True)]


def test_an_unspeakable_sentence_is_skipped() -> None:
    answer = Answer("One.", "bad", "Two.")
    rig = Talk([*COMMAND], ["hi"], [answer])
    say = rig.tts.synthesize

    def synthesize(text: str) -> Iterator[AudioClip]:
        if text == "bad":
            raise VoiceInputError("no")
        return say(text)

    rig.tts.synthesize = synthesize  # type: ignore[method-assign]
    rig.run()
    assert answer.closed == [(["One.", "Two."], True)]
    assert rig.problems == []


@pytest.mark.parametrize("how", ["mute", "cancel", "stop"])
def test_the_user_can_end_a_growing_answer(how: str) -> None:
    answer = Answer("One.", wait=True)
    rig = Talk([*COMMAND], ["hi"], [answer], follow_up_s=5.0)

    def act() -> None:
        assert rig.tts.entered.wait(5)
        getattr(rig.session, how)()
        if how == "mute":
            assert not rig.mic.is_recording
            rig.session.unmute()

    threading.Thread(target=act).start()
    started = time.monotonic()
    rig.run()
    assert time.monotonic() - started < 4
    assert answer.closed[0][1] is False
    assert S.LISTENING not in rig.states[3:], "a cancel ends the whole conversation"


def test_an_answer_that_is_only_shown_can_be_ended_too() -> None:
    answer = Answer("One.", wait=True)
    rig = Talk([*COMMAND], ["hi"], [answer], speak=False)
    threading.Timer(0.3, rig.session.stop).start()
    rig.until = lambda: False
    started = time.monotonic()
    rig.run()
    assert time.monotonic() - started < 3
    assert rig.speaker.played == []
    assert answer.closed == [(["One."], False)]


def test_the_microphone_stays_closed_until_the_first_word_is_ready() -> None:
    go_on = threading.Event()
    seen: list[tuple[bool, ActivationState]] = []

    class Slow(Answer):
        def sentences(self) -> Iterator[str]:
            time.sleep(0.2)
            seen.append((rig.mic.is_recording, rig.controller.state))
            go_on.set()
            yield "One."

    rig = Talk([*COMMAND], ["hi"], [Slow()], barge_in="wake_word")
    rig.run()
    assert go_on.is_set()
    assert seen == [(False, S.PROCESSING)]
    assert S.INTERRUPTIBLE in rig.states


def test_the_recording_is_dropped_before_the_answer() -> None:
    held: list[int] = []
    rig = Talk([*COMMAND], ["hi"], ["ok"])
    capture = rig.session._capture

    def watch(listening: Any) -> Any:
        clip = capture(listening)
        held.append(len(listening.audio) + len(rig.session._recent))
        return clip

    rig.session._capture = watch  # type: ignore[method-assign]
    rig.run()
    assert held == [0]


def test_a_speaker_that_disappears_does_not_end_standby(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    rig = Talk([*COMMAND], ["hi"], ["ok"])
    rig.manager.speaker = Speaker()
    opened = sd.RawOutputStream

    class Gone:
        """A stream whose device was unplugged after it had started."""

        def __init__(self, stream: Any) -> None:
            self._stream = stream

        def __getattr__(self, name: str) -> Any:
            return getattr(self._stream, name)

        @property
        def active(self) -> bool:
            raise PortAudioError("unanticipated host error")

    monkeypatch.setattr(sd, "RawOutputStream", lambda **kw: Gone(opened(**kw)))
    rig.run()
    assert rig.problems == ["The speaker stopped responding."]
    assert rig.states[-2:] == [S.STANDBY, S.DISABLED]
    assert sd.open_streams == []


def test_the_settings_reach_the_session(tmp_path: Path) -> None:
    session = create_standby(
        {"wake": {"speak_reply": False}},
        tmp_path,
        Rig([]).manager,
        reply=lambda _heard: None,
        on_change=lambda _state: None,
        on_problem=lambda _text: None,
        follow_up_s=8.0,
        barge_in="speech",
    )
    settings = session.settings
    assert (settings.speak, settings.follow_up_s, settings.barge_in) == (False, 8.0, "speech")


# Interruptions


def test_a_wake_phrase_interrupts_the_answer() -> None:
    first = Answer("One.", "Two.", wait=True)
    rig = Talk([], ["one", "two"], [first, "ok"], barge_in="wake_word")
    rig.tts.piece_seconds = 0.2
    rig.mic.script = [*COMMAND, *[QUIET] * 8, *TALK[:1], WAKE, *TALK]
    rig.run()
    assert rig.heard == ["one", "two"]
    assert first.closed[0][1] is False
    assert first.cancelled.is_set()
    at = rig.states.index(S.INTERRUPTIBLE)
    assert rig.states[at : at + 3] == [S.INTERRUPTIBLE, S.LISTENING, S.PROCESSING]
    assert S.SPEAKING not in rig.states
    # Standby with the first command, two answers, standby. The second command opened nothing.
    assert rig.mic.opened == 4


def test_repeated_interruptions() -> None:
    answers: list[Any] = [Answer("One.", wait=True) for _ in range(4)]
    kept = list(answers)
    rig = Talk([], ["a", "b", "c", "d", "e"], [*answers, "ok"], barge_in="wake_word")
    rig.mic.script = [*COMMAND, *[QUIET] * 8, *[QUIET, WAKE, *TALK] * 4]
    rig.run()
    assert rig.heard == ["a", "b", "c", "d", "e"]
    assert all(a.closed == [(a.closed[0][0], False)] for a in kept)


def test_silence_after_an_interruption_returns_to_standby() -> None:
    answer = Answer("One.", wait=True)
    rig = Talk([], ["a"], [answer], barge_in="wake_word", start_timeout_s=1.0)
    rig.mic.script = [*COMMAND, *[QUIET] * 8, WAKE]
    rig.run()
    assert rig.heard == ["a"]
    assert rig.states[-3:] == [S.RETURNING, S.STANDBY, S.DISABLED]


def test_mute_closes_the_microphone_during_an_answer() -> None:
    answer = Answer("One.", wait=True)
    rig = Talk([], ["a"], [answer], barge_in="wake_word")
    closed: list[bool] = []

    def mute() -> None:
        closed.append(rig.mic.is_recording)
        rig.session.mute()
        closed.append(rig.mic.is_recording)
        rig.session.stop()

    rig.mic.script = [*COMMAND, *[QUIET] * 8, mute, WAKE]
    rig.run()
    assert closed == [True, False]
    assert answer.closed[0][1] is False


@pytest.mark.parametrize("when", ["opening", "listening"])
def test_without_a_microphone_the_answer_is_still_spoken(when: str) -> None:
    rig = Talk([], ["a"], [Answer("One.")], barge_in="wake_word")
    rig.mic.script = [*COMMAND, *[QUIET] * 8, AudioDeviceError("Gone.")]
    if when == "opening":
        rig.mic.script = [*COMMAND, *[QUIET] * 8]
        start = rig.mic.start

        def fail_second(*, rolling: bool = False) -> None:
            if rig.mic.opened == 1:
                rig.mic.opened += 1
                raise AudioDeviceError("Gone.")
            start(rolling=rolling)

        rig.mic.start = fail_second  # type: ignore[method-assign]
    rig.run()
    assert len(rig.speaker.played) == 2
    assert rig.problems == ["Gone."]


# The detector for interruptions

RATE = 16_000


def _tone(seconds: float, level: float) -> bytes:
    wave = np.sin(np.arange(int(seconds * RATE)) * 0.2) * level * 2**0.5
    return (wave * 32767).astype("<i2").tobytes()


class Room:
    """Plays a clip and feeds the microphone, with a clock that follows the audio."""

    def __init__(self, mode: str, *, voice: bool = True) -> None:
        self.now = 100.0
        self.checked = 0
        self.detector = FakeDetector()
        self.barge = BargeIn(
            mode,
            sample_rate=RATE,
            detector=self.detector,
            find_speech=self._find,
            clock=lambda: self.now,
        )
        self.voice = voice

    def _find(self, _clip: AudioClip) -> list[tuple[float, float]]:
        self.checked += 1
        return [(0.0, 1.0)] if self.voice else []

    def play(self, seconds: float, level: float = 0.1) -> None:
        self.barge.playing(AudioClip(_tone(seconds, level), RATE))

    def hear(self, seconds: float, level: float) -> bool:
        heard = False
        for _ in range(round(seconds * 10)):
            self.now += 0.1
            heard = self.barge.hear(_tone(0.1, level)) or heard
        return heard


def test_her_own_echo_is_not_an_interruption() -> None:
    room = Room("speech")
    room.play(3.0)
    assert not room.hear(3.0, 0.02)


def test_a_voice_above_the_echo_interrupts() -> None:
    room = Room("speech")
    room.play(3.0)
    assert not room.hear(1.0, 0.005)
    assert room.hear(0.5, 0.05)
    assert len(room.barge.start_of_speech()) <= RATE * 2


def test_a_loud_noise_that_is_not_a_voice_does_not_interrupt() -> None:
    room = Room("speech", voice=False)
    room.play(3.0)
    room.hear(1.0, 0.001)
    assert not room.hear(1.0, 0.1)
    assert room.checked > 0


def test_a_short_knock_does_not_interrupt() -> None:
    room = Room("speech")
    room.play(3.0)
    room.hear(1.0, 0.001)
    assert not room.hear(0.2, 0.2)
    assert not room.hear(0.5, 0.001)


def test_the_phrase_in_her_own_words_is_ignored() -> None:
    room = Room("wake_word")
    hears = room.detector.process
    room.detector.process = lambda _pcm: "sam"  # type: ignore[method-assign,assignment]
    room.play(1.0)
    room.detector.process = hears  # type: ignore[method-assign]
    assert not room.barge.hear(WAKE)
    room.now += 2.0
    assert room.barge.hear(WAKE)


@pytest.mark.parametrize("split", [1, 3])
def test_a_phrase_across_two_of_her_sentences_is_heard(split: int) -> None:
    """The check of her next sentence must not make the detector forget the user's words."""

    class Exact(FakeDetector):
        def __init__(self) -> None:
            super().__init__()
            self.memory = b""

        def process(self, pcm: bytes) -> str | None:
            self.memory += pcm
            found = WAKE in self.memory
            if found:
                self.memory = b""
            return "sam" if found else None

        def reset(self) -> None:
            self.memory = b""

    detector = Exact()
    barge = BargeIn("wake_word", sample_rate=RATE, detector=detector, find_speech=lambda _c: [])
    cut = len(WAKE) * split // 4 // 2 * 2
    barge.playing(AudioClip(_tone(0.5, 0.1), RATE))
    assert not barge.hear(QUIET + WAKE[:cut])
    barge.playing(AudioClip(_tone(0.5, 0.1), RATE))
    assert barge.hear(WAKE[cut:])


def test_the_phrase_interrupts_when_she_does_not_say_it() -> None:
    room = Room("wake_word")
    room.play(1.0)
    assert not room.barge.hear(QUIET)
    assert room.barge.hear(WAKE)


# The manager


def test_the_open_microphone_can_be_taken_over_only_while_open() -> None:
    mic = ScriptedMicrophone([])
    manager = VoiceManager(
        stt=FakeEngine("ears"), tts=FakeEngine("mouth"), microphone=mic, speaker=FakeSpeaker()
    )
    assert manager.hear_interruption() == b""
    with pytest.raises(AudioDeviceError):
        manager.continue_recording()
    assert manager.state == "idle"
    manager.open_for_interruption()
    assert manager.hear_interruption() == QUIET
    manager.continue_recording()
    assert manager.state == "recording"
    manager.cancel_recording()
    assert (manager.state, mic.is_recording) == ("idle", False)
    assert StandbySettings().barge_in == "off"


# "Mic off", said aloud


def _unmute_soon(rig: Talk, closed: list[bool]) -> None:
    """Once muted, look at the microphone for a moment, and then press M."""

    def watch() -> None:
        while not rig.session.muted:
            time.sleep(0.005)
        opened = rig.mic.opened
        time.sleep(0.15)
        closed.append(rig.mic.opened == opened and not rig.mic.is_recording)
        rig.session.unmute()

    threading.Thread(target=watch, daemon=True).start()


@pytest.mark.parametrize("barge_in", ["off", "wake_word", "speech"])
def test_mic_off_closes_the_microphone_until_unmute(barge_in: str) -> None:
    script = [*COMMAND, *[QUIET] * 3]
    rig = Talk(
        script, ["mic off"], [MutingAnswer("It is off.")], follow_up_s=1.0, barge_in=barge_in
    )
    closed: list[bool] = []
    _unmute_soon(rig, closed)
    rig.run()
    assert closed == [True]
    assert rig.states == [
        S.STANDBY, S.WAKE_DETECTED, S.LISTENING, S.PROCESSING, S.SPEAKING,
        S.MUTED, S.STANDBY, S.DISABLED,
    ]  # fmt: skip
    assert len(rig.speaker.played) == 2, "the confirmation is spoken, with the microphone closed"


def test_the_next_command_after_a_spoken_mute_works() -> None:
    rig = Talk(
        [*COMMAND, *[QUIET] * 8, *COMMAND], ["mic off", "hello"], [MutingAnswer("Off."), "hi"]
    )
    rig.until = lambda: rig.states.count(S.STANDBY) == 3
    _unmute_soon(rig, [])
    rig.run()
    assert rig.heard == ["mic off", "hello"]
    assert len(rig.speaker.played) == 4


@pytest.mark.parametrize("fault", ["voice", "speaker", "cancel", "silent"])
def test_mic_off_counts_even_if_it_cannot_be_confirmed_aloud(fault: str) -> None:
    rig = Talk([*COMMAND], ["mic off"], [MutingAnswer("Off.")], speak=fault != "silent")
    if fault == "voice":
        rig.tts.error = VoiceBackendError("broken")
    elif fault == "speaker":
        rig.speaker.error = AudioDeviceError("gone")
    elif fault == "cancel":
        rig.on_reply = rig.session.cancel
    closed: list[bool] = []
    _unmute_soon(rig, closed)
    rig.run()
    assert closed == [True]
    assert S.MUTED in rig.states


@pytest.mark.parametrize("barge_in", ["off", "wake_word", "speech"])
def test_be_quiet_waits_for_a_wake_phrase_instead_of_a_follow_up(barge_in: str) -> None:
    script = [*COMMAND, *[QUIET] * 8, *TALK, *COMMAND]
    rig = Talk(
        script, ["chup", "hello"], [PausingAnswer("Okay."), "hi"], follow_up_s=1.0,
        barge_in=barge_in,
    )  # fmt: skip
    rig.until = lambda: rig.states.count(S.STANDBY) == 3
    rig.run()
    assert rig.heard == ["chup", "hello"], "what was said without the phrase was not a message"
    assert rig.states[:7] == [
        S.STANDBY, S.WAKE_DETECTED, S.LISTENING, S.PROCESSING, S.SPEAKING,
        S.RETURNING, S.STANDBY,
    ]  # fmt: skip
    assert len(rig.speaker.played) == 4
