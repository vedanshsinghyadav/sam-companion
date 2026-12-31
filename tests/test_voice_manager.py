"""VoiceManager tests: states, memory rules, stopping, privacy, and cleanup."""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

import pytest

from sam.voice import manager as manager_module
from sam.voice.audio import Microphone
from sam.voice.errors import (
    AudioDeviceError,
    VoiceBackendError,
    VoiceBusyError,
    VoiceInputError,
    VoiceMemoryError,
    VoiceModelMissingError,
)
from sam.voice.manager import VoiceManager
from voice_fakes import SPOKEN, FakeEngine, FakeSoundDevice, FakeSpeaker, clip


@pytest.fixture()
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


@pytest.fixture()
def voice(sd: FakeSoundDevice) -> VoiceManager:
    return VoiceManager(
        stt=FakeEngine("ears"),
        tts=FakeEngine("mouth"),
        microphone=Microphone(max_seconds=1),
        speaker=FakeSpeaker(),
        available_ram_mb=lambda: 4_000.0,
    )


def test_creation_and_status_touch_nothing(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    report = voice.status()
    assert report["state"] == "idle"
    assert report["speech_to_text"]["ready"]
    assert not report["speech_to_text"]["loaded"]
    assert not report["microphone_on"]
    assert sd.streams == []


def test_listen_flow(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    voice.prepare_listening()
    assert sd.streams == []  # Loading a model never opens the microphone.
    voice.start_recording()
    assert voice.state == "recording"
    assert voice.recording_active()
    sd.streams[0].deliver(clip(0.5).pcm)
    captured = voice.stop_recording()
    assert voice.state == "idle"
    assert sd.open_streams == []
    assert voice.transcribe(captured, language="en").text == SPOKEN
    assert voice.stt.languages == ["en"]


def test_recording_ends_at_the_length_limit(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    voice.start_recording()
    sd.streams[0].deliver(clip(2).pcm)
    assert not voice.recording_active()
    assert voice.stop_recording().duration_s == 1.0


def test_microphone_failure_frees_everything(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    voice.start_recording()
    sd.streams[0].active = False
    with pytest.raises(AudioDeviceError):
        voice.recording_active()
    assert voice.state == "idle"
    assert sd.open_streams == []
    voice.start_recording()  # Works again after the device returns.
    voice.cancel_recording()


def test_failed_start_does_not_leave_voice_busy(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    sd.open_error = ValueError("bad rate")
    with pytest.raises(AudioDeviceError):
        voice.start_recording()
    assert voice.state == "idle"


def test_closing_while_the_microphone_opens_leaves_it_closed(
    voice: VoiceManager, sd: FakeSoundDevice, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = voice.microphone.start

    def slow_start(*, rolling: bool = False) -> None:
        voice.cancel_recording()  # From another thread in real life.
        start(rolling=rolling)

    monkeypatch.setattr(voice.microphone, "start", slow_start)
    with pytest.raises(AudioDeviceError, match="while it was opening"):
        voice.start_recording()
    assert sd.open_streams == []
    assert voice.state == "idle"


def test_a_device_that_disappears_is_a_microphone_fault(
    voice: VoiceManager, sd: FakeSoundDevice
) -> None:
    voice.start_recording()

    def gone(_stream: object) -> bool:
        raise sd.PortAudioError("unplugged")

    stream = sd.open_streams[0]
    active = property(gone, lambda _stream, _value: None)
    stream.__class__ = type("GoneStream", (type(stream),), {"active": active})
    with pytest.raises(AudioDeviceError, match="stopped responding"):
        voice.recording_active()
    assert not voice.microphone.is_recording
    assert voice.state == "idle"


def test_only_one_operation_at_a_time(voice: VoiceManager) -> None:
    voice.start_recording()
    for action in (
        voice.start_recording,
        voice.prepare_listening,
        lambda: voice.speak("hello"),
        lambda: voice.transcribe(clip()),
    ):
        with pytest.raises(VoiceBusyError, match="recording"):
            action()
    voice.cancel_recording()
    assert voice.speak("hello")


def test_only_one_model_is_loaded(voice: VoiceManager) -> None:
    voice.stt.on_load = lambda: _expect(not voice.tts.is_loaded)
    voice.tts.on_load = lambda: _expect(not voice.stt.is_loaded)
    voice.transcribe(clip())
    voice.speak("hello")
    voice.transcribe(clip())
    voice.transcribe(clip())
    assert voice.stt.loads == 2  # Kept between uses, reloaded only after the switch.
    assert voice.tts.loads == 1


def _expect(condition: bool) -> None:
    assert condition


def test_low_memory_is_refused_before_loading(voice: VoiceManager) -> None:
    voice._available_ram_mb = lambda: 100.0
    with pytest.raises(VoiceMemoryError, match="100 MB is free"):
        voice.prepare_listening()
    assert voice.stt.loads == 0
    assert voice.state == "idle"


def test_missing_model_is_named(voice: VoiceManager) -> None:
    voice.stt.gaps = ["model.bin"]
    with pytest.raises(VoiceModelMissingError, match=r"model\.bin.*never downloads"):
        voice.prepare_listening()
    assert not voice.status()["speech_to_text"]["ready"]


def test_engine_failure_leaves_voice_usable(voice: VoiceManager) -> None:
    voice.stt.error = voice.tts.error = VoiceBackendError("engine failed")
    with pytest.raises(VoiceBackendError):
        voice.transcribe(clip())
    with pytest.raises(VoiceBackendError):
        voice.speak("hello")
    voice.stt.error = voice.tts.error = None
    assert voice.speak("hello")
    assert voice.transcribe(clip()).text


def test_speaks_every_piece(voice: VoiceManager) -> None:
    voice.tts.pieces = 6
    assert voice.speak("hello") is True
    assert len(voice.speaker.played) == 6


@pytest.mark.parametrize("how", ["callback", "method", "while_generating"])
def test_speech_can_be_stopped(voice: VoiceManager, how: str) -> None:
    voice.tts.pieces = 100
    voice.tts.piece_seconds = 5.0
    if how == "while_generating":
        voice.tts.hold = threading.Event()
        threading.Timer(0.3, voice.tts.hold.set).start()
    started = time.monotonic()
    if how == "method":
        threading.Timer(0.1, voice.stop_speaking).start()
        finished = voice.speak("hello")
    else:
        finished = voice.speak("hello", should_stop=lambda: time.monotonic() - started > 0.1)
    assert finished is False
    assert time.monotonic() - started < 2
    assert not voice.speaker.is_playing
    assert not any(t.name == "sam-voice-tts" for t in threading.enumerate())
    voice.tts.pieces, voice.tts.piece_seconds, voice.tts.hold = 1, 0.01, None
    assert voice.speak("again") is True


def test_unplugged_speaker_does_not_hang(
    voice: VoiceManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manager_module, "_SPEAKER_GRACE_S", 0.05)
    voice.speaker.stuck = True
    with pytest.raises(AudioDeviceError, match="speaker"):
        voice.speak("hello")
    assert voice.state == "idle"


@pytest.mark.parametrize("text", ["", "  \n ", "a" * 5_001])
def test_unusable_text_loads_nothing(voice: VoiceManager, text: str) -> None:
    with pytest.raises(VoiceInputError):
        voice.speak(text)
    assert voice.tts.loads == 0


def test_close_frees_everything(voice: VoiceManager, sd: FakeSoundDevice) -> None:
    voice.prepare_listening()
    voice.start_recording()
    voice.close()
    voice.close()
    assert voice.state == "idle"
    assert sd.open_streams == []
    assert not voice.stt.is_loaded


def test_close_waits_for_a_running_model(voice: VoiceManager) -> None:
    voice.stt.hold = threading.Event()
    heard = []
    worker = threading.Thread(target=lambda: heard.append(voice.transcribe(clip())))
    worker.start()
    assert voice.stt.entered.wait(2)
    threading.Timer(0.1, voice.stt.hold.set).start()
    voice.close()
    worker.join(2)
    assert heard
    assert not voice.stt.is_loaded


def test_nothing_private_is_logged_or_written(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    voice.start_recording()
    sd.streams[0].deliver(clip(0.5).pcm)
    result = voice.transcribe(voice.stop_recording())
    voice.speak(result.text)
    assert SPOKEN not in caplog.text
    assert SPOKEN not in repr(result)
    assert "Microphone on" in caplog.text
    assert "Microphone off" in caplog.text
    assert list(tmp_path.rglob("*")) == []


def test_models_are_not_freed_in_the_middle_of_a_conversation(voice: VoiceManager) -> None:
    """Between two sentences nothing is busy, but the next one needs the models at once."""
    voice.prepare_listening()
    voice.keep_both_loaded = True
    assert not voice.free_model(listening=True) and voice.stt.is_loaded
    voice.keep_both_loaded = False
    assert voice.free_model(listening=True) and not voice.stt.is_loaded
