"""Microphone and speaker tests against a fake audio system."""

from __future__ import annotations

import sys
import threading
import time

import pytest

from sam.voice import audio
from sam.voice.audio import Microphone, Speaker, list_devices
from sam.voice.errors import AudioDeviceError, VoiceBackendError, VoiceBusyError, VoiceInputError
from sam.voice.interfaces import AudioClip
from voice_fakes import FakeSoundDevice, PortAudioError, clip


@pytest.fixture()
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


def test_devices_are_listed_without_opening_them(sd: FakeSoundDevice) -> None:
    found = list_devices()
    assert [(d.name, d.is_input, d.is_default) for d in found] == [
        ("Mic Array", True, True),
        ("Speakers", False, True),
        ("USB Mic", True, False),
    ]
    assert sd.streams == []


def test_creating_a_microphone_opens_nothing(sd: FakeSoundDevice) -> None:
    mic = Microphone()
    assert not mic.is_recording
    assert sd.streams == []


def test_recording_returns_exactly_what_was_captured(sd: FakeSoundDevice) -> None:
    mic = Microphone(sample_rate=16_000)
    mic.start()
    stream = sd.streams[0]
    assert stream.kwargs["samplerate"] == 16_000
    assert stream.kwargs["channels"] == 1
    assert mic.is_recording
    stream.deliver(b"\x01\x00" * 100)
    stream.deliver(b"\x02\x00" * 50)
    captured = mic.stop()
    assert captured.pcm == b"\x01\x00" * 100 + b"\x02\x00" * 50
    assert not mic.is_recording
    assert sd.open_streams == []


def test_standby_keeps_only_the_newest_audio(sd: FakeSoundDevice) -> None:
    mic = Microphone(max_seconds=1)
    mic.start(rolling=True)
    assert sd.streams[0].kwargs["blocksize"] == 1_600
    for number in range(50):
        sd.streams[0].deliver(bytes([number, 0]) * 1_600)
    assert len(mic._buffer) == int(audio.ROLLING_S * 32_000)
    newest = mic.read(1)
    assert newest[-2:] == bytes([49, 0])
    assert newest[:2] == bytes([30, 0])
    assert mic.read(0.01) == b""
    mic.cancel()
    assert mic._buffer == b""


def test_waiting_for_audio_ends_when_the_microphone_closes(sd: FakeSoundDevice) -> None:
    mic = Microphone()
    mic.start(rolling=True)
    threading.Timer(0.05, mic.cancel).start()
    started = time.monotonic()
    assert mic.read(10) == b""
    assert time.monotonic() - started < 5
    assert mic.read(10) == b"", "a closed microphone answers at once"


def test_a_normal_recording_after_standby_is_not_shortened(sd: FakeSoundDevice) -> None:
    mic = Microphone()
    mic.start(rolling=True)
    mic.cancel()
    mic.start()
    assert sd.streams[1].kwargs["blocksize"] == 0
    sd.streams[1].deliver(b"\x01\x00" * 16_000 * 5)
    assert mic.stop().duration_s == 5


def test_nothing_is_kept_between_recordings(sd: FakeSoundDevice) -> None:
    mic = Microphone()
    for _ in range(5):
        mic.start()
        sd.streams[-1].deliver(b"\x01\x00" * 10)
        assert len(mic.stop().pcm) == 20
        assert len(mic._buffer) == 0
    mic.start()
    sd.streams[-1].deliver(b"\x01\x00" * 10)
    mic.cancel()
    assert len(mic._buffer) == 0
    assert sd.open_streams == []


def test_recording_length_is_capped(sd: FakeSoundDevice) -> None:
    mic = Microphone(sample_rate=8_000, max_seconds=1)
    mic.start()
    for _ in range(5):
        sd.streams[0].deliver(b"\x01\x00" * 4_000)
    assert mic.is_full
    assert mic.stop().duration_s == 1.0


def test_second_start_is_refused(sd: FakeSoundDevice) -> None:
    mic = Microphone()
    mic.start()
    with pytest.raises(VoiceBusyError):
        mic.start()
    assert len(sd.streams) == 1
    mic.cancel()


@pytest.mark.parametrize("stage", ["open_error", "start_error"])
def test_blocked_microphone_gives_a_helpful_error(sd: FakeSoundDevice, stage: str) -> None:
    setattr(sd, stage, PortAudioError("denied"))
    mic = Microphone()
    with pytest.raises(AudioDeviceError, match="Privacy & security"):
        mic.start()
    assert not mic.is_recording
    assert sd.open_streams == []


def test_missing_devices_are_reported(sd: FakeSoundDevice) -> None:
    with pytest.raises(AudioDeviceError, match="was not found"):
        Microphone(device="Studio").start()
    sd.devices = sd.devices[1:2]
    with pytest.raises(AudioDeviceError, match="No microphone"):
        Microphone().start()
    sd.devices = []
    with pytest.raises(AudioDeviceError, match="No speaker"):
        Speaker().play(clip())


def test_device_can_be_chosen_by_part_of_its_name(sd: FakeSoundDevice) -> None:
    mic = Microphone(device="usb")
    mic.start()
    assert sd.streams[0].kwargs["device"] == 2
    mic.cancel()
    with pytest.raises(AudioDeviceError, match="More than one"):
        Microphone(device="mic").start()


@pytest.mark.parametrize("failure", ["inactive", "stalled"])
def test_disconnected_microphone_is_detected(
    sd: FakeSoundDevice, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    mic = Microphone()
    mic.start()
    mic.check()
    if failure == "inactive":
        sd.streams[0].active = False
    else:
        monkeypatch.setattr(audio, "STALL_TIMEOUT_S", -1.0)
    with pytest.raises(AudioDeviceError, match="stopped responding"):
        mic.check()
    assert not mic.is_recording
    assert sd.open_streams == []


def test_stop_without_start(sd: FakeSoundDevice) -> None:
    with pytest.raises(AudioDeviceError):
        Microphone().stop()
    Microphone().cancel()
    Speaker().stop()


def test_speaker_plays_everything_then_silence(sd: FakeSoundDevice) -> None:
    speaker = Speaker()
    speaker.play(AudioClip(b"\x05\x00" * 6, 24_000))
    stream = sd.streams[0]
    assert stream.kwargs["samplerate"] == 24_000
    assert stream.pull(8) == b"\x05\x00" * 4
    assert speaker.is_playing
    assert stream.pull(8) == b"\x05\x00" * 2 + bytes(4)
    assert not speaker.is_playing
    speaker.stop()
    assert sd.open_streams == []


def test_speaker_stops_at_once_and_replaces_playback(sd: FakeSoundDevice) -> None:
    speaker = Speaker()
    speaker.play(clip())
    speaker.play(clip())
    assert len(sd.open_streams) == 1
    speaker.stop()
    assert not speaker.is_playing
    assert sd.open_streams == []


def test_missing_audio_package_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    with pytest.raises(VoiceBackendError, match="not installed"):
        Microphone().start()


def test_invalid_audio_is_refused() -> None:
    with pytest.raises(VoiceInputError):
        AudioClip(b"\x01", 16_000)
    with pytest.raises(VoiceInputError):
        AudioClip(b"", 100)
    assert "pcm" not in repr(clip())
