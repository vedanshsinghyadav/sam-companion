"""Wake-word standby tests: full sessions with fake audio, engines, and detector."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from sam.voice import standby
from sam.voice.activation import MICROPHONE_STATES, ActivationController, ActivationState
from sam.voice.audio import Microphone
from sam.voice.errors import (
    AudioDeviceError,
    VoiceBackendError,
    VoiceBusyError,
    VoiceMemoryError,
    VoiceModelMissingError,
)
from sam.voice.interfaces import Transcript
from sam.voice.manager import VoiceManager
from sam.voice.standby import StandbySession, StandbySettings
from voice_fakes import (
    NO_SIGNAL,
    QUIET,
    SPEECH,
    SPOKEN,
    WAKE,
    FakeDetector,
    FakeEngine,
    FakeSoundDevice,
    FakeSpeaker,
    ScriptedMicrophone,
)

S = ActivationState
COMMAND = [QUIET, WAKE, *[QUIET] * 5, *[SPEECH] * 10, *[QUIET] * 5]
CYCLE = [S.WAKE_DETECTED, S.LISTENING, S.PROCESSING, S.SPEAKING, S.RETURNING, S.STANDBY]


class Rig:
    """A session with every part faked, which stops itself when `until` is true."""

    def __init__(
        self,
        script: list[Any],
        *,
        microphone: Any = None,
        free_mb: float = 4_000,
        **settings: Any,
    ) -> None:
        self.mic = microphone or ScriptedMicrophone(script)
        self.stt, self.tts = FakeEngine("ears"), FakeEngine("mouth")
        self.detector = FakeDetector()
        self.speaker = FakeSpeaker()
        self.free_mb = free_mb
        self.manager = VoiceManager(
            stt=self.stt,
            tts=self.tts,
            microphone=self.mic,
            speaker=self.speaker,
            available_ram_mb=lambda: self.free_mb,
        )
        self.states: list[ActivationState] = []
        self.heard: list[str] = []
        self.problems: list[str] = []
        self.answer: str | None = "ok"
        self.on_reply: Callable[[], None] = lambda: None
        self.controller = ActivationController(cooldown_s=0, on_change=self._changed)
        self.session = StandbySession(
            self.manager,
            self.detector,
            self.controller,
            StandbySettings(**settings),
            reply=self._reply,
            on_problem=self.problems.append,
        )
        self.until: Callable[[], bool] = lambda: self.states[-1:] == [S.STANDBY]
        self.deadline = time.monotonic() + 10
        if microphone is None:
            self.mic.after_script = self._maybe_stop

    def _changed(self, state: ActivationState) -> None:
        self.states.append(state)
        if state not in MICROPHONE_STATES:
            assert not self.mic.is_recording, f"microphone open while {state.value}"

    def _reply(self, heard: Transcript) -> str | None:
        assert not self.mic.is_recording
        self.heard.append(heard.text)
        self.on_reply()
        return self.answer

    def _maybe_stop(self) -> None:
        if self.until() or time.monotonic() > self.deadline:
            self.session.stop()

    def run(self) -> Rig:
        self.session.run()
        assert time.monotonic() < self.deadline, "the session did not finish by itself"
        self.assert_clean()
        return self

    def assert_clean(self) -> None:
        assert not self.mic.is_recording
        assert not self.stt.is_loaded
        assert not self.tts.is_loaded
        assert not self.detector.is_loaded
        assert self.manager.state == "idle"
        assert self.controller.state is S.DISABLED


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(standby, "_RETRY_DELAYS_S", (0.01, 0.01, 0.01))


def test_a_whole_conversation_turn() -> None:
    rig = Rig([*COMMAND]).run()
    assert rig.states == [S.STANDBY, *CYCLE, S.DISABLED]
    assert rig.heard == [SPOKEN]
    assert len(rig.speaker.played) == 2
    assert rig.mic.opened == 2, "standby and command share one microphone session"
    assert rig.controller.last_event.phrase_id == "sam"


def test_many_turns_leave_nothing_running() -> None:
    before = threading.active_count()
    rig = Rig([])
    rig.mic.script = COMMAND * 1
    turns = 25

    def again() -> None:
        if rig.states[-1:] == [S.STANDBY]:
            if len(rig.heard) == turns:
                rig.session.stop()
            else:
                rig.mic.script = [*COMMAND]

    rig.mic.after_script = again
    rig.run()
    assert len(rig.heard) == turns
    assert rig.states == [S.STANDBY, *CYCLE * turns, S.DISABLED]
    assert threading.active_count() == before


def test_silence_and_talk_without_the_phrase_do_nothing() -> None:
    rig = Rig([QUIET] * 50 + [SPEECH] * 50).run()
    assert rig.states == [S.STANDBY, S.DISABLED]
    assert rig.stt.loads == 0


def test_a_phrase_without_a_command_returns_to_standby() -> None:
    rig = Rig([WAKE], start_timeout_s=1.0).run()
    assert rig.states == [
        S.STANDBY,
        S.WAKE_DETECTED,
        S.LISTENING,
        S.RETURNING,
        S.STANDBY,
        S.DISABLED,
    ]
    assert rig.heard == []


def test_the_end_of_the_phrase_itself_is_not_a_command() -> None:
    rig = Rig([QUIET, WAKE, SPEECH, SPEECH], start_timeout_s=1.0).run()
    assert rig.heard == []


def test_repeating_the_phrase_while_active_starts_nothing_new() -> None:
    rig = Rig([QUIET, WAKE, WAKE, WAKE, *[SPEECH] * 10]).run()
    assert rig.states.count(S.WAKE_DETECTED) == 1
    assert len(rig.heard) == 1


def test_a_command_that_never_pauses_is_cut_at_the_limit() -> None:
    rig = Rig([WAKE, *[SPEECH] * 200], max_command_s=3.0).run()
    assert len(rig.heard) == 1


def test_one_command_only_when_not_returning_to_standby() -> None:
    rig = Rig([*COMMAND], return_to_standby=False)
    rig.until = lambda: False
    rig.run()
    assert rig.states == [S.STANDBY, *CYCLE[:-1], S.DISABLED]


def test_no_answer_means_no_speech() -> None:
    rig = Rig([*COMMAND])
    rig.answer = None
    rig.run()
    assert S.SPEAKING not in rig.states
    assert rig.speaker.played == []
    assert not rig.tts.entered.is_set(), "loaded in advance, but nothing was generated"


@pytest.mark.parametrize("settings", [{"free_mb": 1_000}, {"speak": False}])
def test_the_voice_is_not_loaded_early_without_room_or_need(settings: dict[str, Any]) -> None:
    rig = Rig([*COMMAND], **settings)
    rig.answer = None
    rig.run()
    assert rig.heard == [SPOKEN]
    assert rig.tts.loads == 0


def test_unrecognized_speech_is_not_answered() -> None:
    rig = Rig([*COMMAND])
    rig.stt.text = "  "
    rig.run()
    assert rig.heard == []


def test_a_short_command_right_after_the_phrase_is_heard() -> None:
    rig = Rig([*[QUIET] * 4, WAKE, QUIET, SPEECH, SPEECH, *[QUIET] * 5]).run()
    assert rig.heard == [SPOKEN]


def test_a_speaker_fault_is_not_a_microphone_fault() -> None:
    rig = Rig([*COMMAND], return_to_standby=False)
    rig.until = lambda: False

    def play(_clip: Any) -> None:
        raise AudioDeviceError("The speaker could not be opened.")

    rig.speaker.play = play
    rig.run()
    assert rig.problems == ["The speaker could not be opened."]
    assert S.ERROR not in rig.states
    assert rig.mic.opened == 1, "one command only means one"


# Mute, cancel, stop


def test_mute_in_standby_closes_the_microphone_until_unmute() -> None:
    rig = Rig([QUIET])
    closed: list[bool] = []

    def mute() -> None:
        rig.session.mute()
        closed.append(not rig.mic.is_recording)

        def later() -> None:
            time.sleep(0.1)
            closed.append(not rig.mic.is_recording and rig.mic.opened == 1)
            rig.session.unmute()

        threading.Thread(target=later).start()

    rig.mic.script = [QUIET, mute, WAKE]
    rig.until = lambda: rig.states.count(S.STANDBY) == 2
    rig.run()
    assert closed == [True, True]
    assert rig.states[:3] == [S.STANDBY, S.MUTED, S.STANDBY]


def test_mute_while_listening_drops_the_command() -> None:
    rig = Rig([])
    rig.mic.script = [WAKE, SPEECH, SPEECH, rig.session.mute, rig.session.unmute]
    rig.until = lambda: rig.states.count(S.STANDBY) == 2
    rig.run()
    assert rig.heard == []
    assert S.PROCESSING not in rig.states
    assert S.ERROR not in rig.states
    assert rig.problems == [], "muting is not a fault"


def test_a_command_from_before_a_mute_never_runs_after_unmute() -> None:
    rig = Rig([*COMMAND])

    def transcribe(_clip: Any, *, language: str | None = None) -> Transcript:
        rig.session.mute()
        rig.session.unmute()
        return Transcript(SPOKEN, "hi", 0.9, 1.0, 0.1, "ears")

    rig.stt.transcribe = transcribe
    rig.until = lambda: rig.states.count(S.STANDBY) == 2
    rig.run()
    assert rig.heard == []


def test_mute_stops_speech_at_once() -> None:
    rig = Rig([*COMMAND])
    rig.tts.pieces = 100
    rig.tts.piece_seconds = 0.2
    threading.Timer(0.5, lambda: (rig.session.mute(), rig.session.unmute())).start()
    started = time.monotonic()
    rig.until = lambda: rig.states.count(S.STANDBY) == 2
    rig.run()
    assert time.monotonic() - started < 5
    assert len(rig.speaker.played) < 10


def test_muted_before_the_start_never_opens_the_microphone() -> None:
    rig = Rig([])
    rig.session.mute()
    threading.Timer(0.1, rig.session.stop).start()
    rig.run()
    assert rig.mic.opened == 0


def test_cancel_drops_only_the_current_command() -> None:
    rig = Rig([])
    rig.mic.script = [
        rig.session.cancel,  # Nothing to cancel in standby: must not affect the next command.
        *COMMAND[:8],
        rig.session.cancel,
    ]
    first_done = lambda: rig.states.count(S.STANDBY) == 2  # noqa: E731
    replayed: list[bool] = []

    def after() -> None:
        if first_done() and not replayed:
            replayed.append(True)
            rig.mic.script = [*COMMAND]
        elif rig.states.count(S.STANDBY) == 3 or time.monotonic() > rig.deadline:
            rig.session.stop()

    rig.mic.after_script = after
    rig.run()
    assert rig.heard == [SPOKEN]


@pytest.mark.parametrize("how", ["cancel", "mute and unmute"])
def test_a_late_cancel_does_not_drop_the_next_command(how: str) -> None:
    rig = Rig([*COMMAND])
    start = rig.mic.start

    def slow_start(*, rolling: bool = False) -> None:
        if rig.mic.opened == 1:  # The user acts while the microphone opens again.
            rig.mic.script = [*COMMAND]
            if how == "cancel":
                rig.session.cancel()
            else:
                rig.session._cancelled.set()
        start(rolling=rolling)

    rig.mic.start = slow_start
    rig.until = lambda: rig.states.count(S.STANDBY) == 3
    rig.run()
    assert rig.heard == [SPOKEN, SPOKEN]


def test_a_slow_listener_cannot_block_mute() -> None:
    rig = Rig([QUIET])
    entered, release = threading.Event(), threading.Event()

    def slow(state: ActivationState) -> None:
        if state is S.STANDBY:
            entered.set()
            release.wait(5)

    rig.controller._on_change = slow
    worker = threading.Thread(target=rig.session.run)
    worker.start()
    assert entered.wait(5)
    started = time.monotonic()
    rig.session.mute()
    assert not rig.mic.is_recording
    assert time.monotonic() - started < 1
    release.set()
    rig.session.stop()
    worker.join(5)
    assert not worker.is_alive()


@pytest.mark.parametrize("state", [S.STANDBY, S.LISTENING, S.PROCESSING, S.SPEAKING])
def test_stop_works_in_every_state_and_is_final(state: ActivationState) -> None:
    rig = Rig([*COMMAND])
    rig.until = lambda: False
    original = rig._changed

    def changed(new: ActivationState) -> None:
        original(new)
        if new is state:
            threading.Thread(target=rig.session.stop).start()

    rig.controller._on_change = changed
    rig.run()
    opened = rig.mic.opened
    rig.session.unmute()
    rig.session.mute()
    assert rig.mic.opened == opened
    assert not rig.mic.is_recording


# Failures


def test_a_lost_microphone_is_retried_and_recovers() -> None:
    rig = Rig([QUIET, AudioDeviceError("Gone."), *COMMAND])
    rig.until = lambda: bool(rig.heard) and rig.states[-1] is S.STANDBY
    rig.run()
    assert rig.states[:3] == [S.STANDBY, S.ERROR, S.STANDBY]
    assert rig.heard == [SPOKEN]
    assert "Gone." in rig.problems[0]


def test_losing_the_microphone_during_a_command_drops_it() -> None:
    rig = Rig([WAKE, SPEECH, AudioDeviceError("Gone.")])
    rig.until = lambda: rig.states.count(S.STANDBY) == 2
    rig.run()
    assert rig.heard == []
    assert S.ERROR in rig.states


def test_a_blocked_microphone_ends_the_session_after_a_few_tries() -> None:
    rig = Rig([])
    rig.mic.open_errors = [AudioDeviceError("Not allowed.")] * 9
    with pytest.raises(AudioDeviceError, match="Not allowed"):
        rig.session.run()
    assert len(rig.mic.open_errors) == 9 - 4
    rig.assert_clean()


def test_mute_and_stop_interrupt_a_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(standby, "_RETRY_DELAYS_S", (60.0,))
    rig = Rig([AudioDeviceError("Gone.")])
    threading.Timer(0.1, rig.session.mute).start()
    threading.Timer(0.2, rig.session.stop).start()
    started = time.monotonic()
    rig.run()
    assert time.monotonic() - started < 5
    assert rig.mic.opened == 1


@pytest.mark.parametrize("keys", [["cancel"], ["mute", "unmute"]])
def test_keys_during_a_retry_wait_do_not_cause_hurried_retries(
    monkeypatch: pytest.MonkeyPatch, keys: list[str]
) -> None:
    monkeypatch.setattr(standby, "_RETRY_DELAYS_S", (0.2, 0.2, 0.2))
    rig = Rig([])
    tries: list[float] = []

    def refuse(*, rolling: bool = False) -> None:
        tries.append(time.monotonic())
        raise AudioDeviceError("Gone.")

    rig.mic.start = refuse  # type: ignore[method-assign]
    threading.Timer(0.1, lambda: [getattr(rig.session, key)() for key in keys]).start()
    with pytest.raises(AudioDeviceError):
        rig.session.run()
    assert len(tries) <= 5
    assert len(rig.problems) >= 3, "every failure is explained"


def test_low_memory_is_explained_and_standby_goes_on() -> None:
    rig = Rig([*COMMAND], free_mb=100)
    rig.run()
    assert any("Not enough free memory" in p for p in rig.problems)
    assert rig.states[-2:] == [S.STANDBY, S.DISABLED]
    assert rig.heard == []


def test_a_recognition_failure_is_explained_and_standby_goes_on() -> None:
    rig = Rig([*COMMAND])
    rig.stt.error = VoiceBackendError("Speech recognition failed.")
    rig.run()
    assert rig.problems == ["Speech recognition failed."]
    assert rig.states[-2:] == [S.STANDBY, S.DISABLED]


def test_a_detector_failure_closes_the_microphone() -> None:
    rig = Rig([QUIET])
    rig.detector.error = RuntimeError("engine")
    with pytest.raises(RuntimeError):
        rig.session.run()
    rig.assert_clean()


def test_a_failing_reply_closes_everything() -> None:
    rig = Rig([*COMMAND])

    def fail() -> None:
        raise RuntimeError("brain")

    rig.on_reply = fail
    with pytest.raises(RuntimeError):
        rig.session.run()
    rig.assert_clean()


def test_missing_model_or_memory_never_opens_the_microphone() -> None:
    rig = Rig([])
    rig.detector.gaps = ["model"]
    with pytest.raises(VoiceModelMissingError):
        rig.session.run()
    low = Rig([], free_mb=1)
    with pytest.raises(VoiceMemoryError):
        low.session.run()
    assert rig.mic.opened == low.mic.opened == 0


def test_a_silent_device_is_reported_once() -> None:
    rig = Rig([NO_SIGNAL] * 80).run()
    assert len(rig.problems) == 1
    assert "no sound at all" in rig.problems[0]


# Privacy


def test_no_words_or_audio_reach_the_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        Rig([*COMMAND]).run()
    assert "Wake phrase heard: sam." in caplog.text
    assert SPOKEN not in caplog.text


def test_standby_forgets_old_audio() -> None:
    rig = Rig([SPEECH] * 300)
    sizes: list[int] = []
    rig.until = lambda: sizes.append(len(rig.session._recent)) or True
    rig.run()
    assert sizes[0] <= 16_000, "at most half a second"


def test_nothing_heard_is_kept_while_muted_or_thinking() -> None:
    rig = Rig([*COMMAND])
    kept: list[int] = []
    resets: list[int] = []

    def mute_during_reply() -> None:
        rig.session.mute()
        resets.append(rig.detector.resets)

        def later() -> None:
            time.sleep(0.1)
            kept.append(len(rig.session._recent))
            resets.append(rig.detector.resets)
            rig.session.stop()

        threading.Thread(target=later).start()

    rig.on_reply = mute_during_reply
    rig.run()
    assert kept == [0]
    assert resets[1] > resets[0]


def test_a_failed_start_leaves_other_voice_work_alone() -> None:
    rig = Rig([])
    rig.manager.start_recording(rolling=True)
    with pytest.raises(VoiceBusyError):
        rig.session.run()
    assert rig.mic.is_recording
    rig.manager.cancel_recording()


def test_with_the_real_microphone_class(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole path from the audio callback to the reply, with mute from another thread."""
    sd = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    rig = Rig([], microphone=Microphone())
    worker = threading.Thread(target=rig.session.run)
    worker.start()

    def wait_for(test: Callable[[], bool]) -> None:
        end = time.monotonic() + 5
        while not test():
            assert time.monotonic() < end, rig.states
            time.sleep(0.002)

    def play(blocks: list[bytes]) -> None:
        for block in blocks:
            stream = sd.streams[-1]
            if stream.closed:
                return
            stream.deliver(block)
            time.sleep(0.003)

    try:
        wait_for(lambda: rig.states[-1:] == [S.STANDBY])
        play([*COMMAND, *[QUIET] * 40])
        wait_for(lambda: rig.states.count(S.STANDBY) == 2)
        assert rig.heard == [SPOKEN]
        assert len(sd.open_streams) == 1
        rig.session.mute()
        assert sd.open_streams == []
        time.sleep(0.05)
        assert sd.open_streams == []
        rig.session.unmute()
        wait_for(lambda: rig.states.count(S.STANDBY) == 3)
    finally:
        rig.session.stop()
        assert sd.open_streams == []
        worker.join(5)
    assert not worker.is_alive()
    rig.assert_clean()
