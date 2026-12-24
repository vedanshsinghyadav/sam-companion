"""Wake detector tests. The real model runs only when SAM_VOICE_MODELS is set."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sam.voice import wake
from sam.voice.errors import VoiceBackendError, VoiceInputError
from sam.voice.interfaces import AudioClip, WakeDetector
from sam.voice.phrases import BUILTIN_PHRASES, LEXICON, MODEL_ID, SOUNDS, phrases_from_config
from sam.voice.stt import _samples
from sam.voice.tts import KokoroTts
from sam.voice.wake import SherpaWakeDetector, _paused_before

RATE = wake.WAKE_RATE
RNG = np.random.default_rng(1)


def _sound(seconds: float, level: float) -> Any:
    return (RNG.normal(size=int(seconds * RATE)) * level).astype(np.float32)


def _pcm(samples: Any) -> bytes:
    return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


class FakeSpotter:
    """Finds a phrase in the listener that has heard a chosen number of samples."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.lines = Path(kwargs["keywords_file"]).read_text(encoding="utf-8").splitlines()
        self.find_at: list[tuple[float, float]] = []  # (heard after, phrase length), seconds
        self.streams = 0
        self.keyword_spotter = self

    def create_stream(self) -> Any:
        self.streams += 1
        stream = SimpleNamespace(size=0, ready=False)

        def accept(rate: int, samples: Any) -> None:
            assert rate == RATE
            assert samples.dtype == np.float32
            stream.size += len(samples)
            stream.ready = True

        stream.accept_waveform = accept
        return stream

    def is_ready(self, stream: Any) -> bool:
        return stream.ready

    def decode_stream(self, stream: Any) -> None:
        stream.ready = False

    def get_result(self, stream: Any) -> Any:
        if self.find_at and stream.size >= self.find_at[0][0] * RATE:
            _, length = self.find_at.pop(0)
            return SimpleNamespace(keyword="sam ", timestamps=[0.3, 0.3 + length])
        return SimpleNamespace(keyword="", timestamps=[])


@pytest.fixture()
def models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Small stand-in model files with matching checksums, and a fake engine."""
    folder = tmp_path / MODEL_ID
    folder.mkdir()
    for name in wake.MODEL_FILES:
        (folder / name).write_bytes(name.encode())
    sums = {name: hashlib.sha256(name.encode()).hexdigest() for name in wake.MODEL_FILES}
    monkeypatch.setattr(wake, "MODEL_FILES", sums)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", SimpleNamespace(KeywordSpotter=FakeSpotter))
    return tmp_path


def _loaded(models: Path) -> SherpaWakeDetector:
    detector = SherpaWakeDetector(models, phrases_from_config({}))
    detector.load()
    return detector


def _feed(detector: SherpaWakeDetector, samples: Any) -> list[str]:
    pcm = _pcm(samples)
    found = [detector.process(pcm[i : i + 3200]) for i in range(0, len(pcm), 3200)]
    return [f for f in found if f]


def test_detector_follows_the_interface(tmp_path: Path) -> None:
    assert isinstance(SherpaWakeDetector(tmp_path, []), WakeDetector)


def test_missing_files_are_listed_without_loading(tmp_path: Path) -> None:
    detector = SherpaWakeDetector(tmp_path, phrases_from_config({}))
    assert any(LEXICON in gap for gap in detector.missing())
    assert not detector.is_loaded


def test_enabled_phrases_reach_the_engine_on_one_cpu_thread(models: Path) -> None:
    detector = _loaded(models)
    lines = detector._spotter.lines
    assert lines[0] == "S AE1 M :1.5 #0.05 @sam"
    assert len(lines) == 6
    assert all(line.endswith(("@sam", "@hey_samriddhi")) for line in lines)
    assert detector._spotter.kwargs["num_threads"] == 1
    assert detector._spotter.kwargs["provider"] == "cpu"
    assert not Path(detector._spotter.kwargs["keywords_file"]).exists()


def test_a_changed_model_file_is_refused(models: Path) -> None:
    (models / MODEL_ID / LEXICON).write_bytes(b"swapped")
    detector = SherpaWakeDetector(models, phrases_from_config({}))
    with pytest.raises(VoiceBackendError, match="damaged or was changed"):
        detector.load()
    assert not detector.is_loaded


def test_engine_failure_is_reported_and_leaves_nothing_behind(
    models: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail(**_kwargs: Any) -> None:
        raise RuntimeError("bad graph")

    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setitem(sys.modules, "sherpa_onnx", SimpleNamespace(KeywordSpotter=fail))
    detector = SherpaWakeDetector(models, phrases_from_config({}))
    with pytest.raises(VoiceBackendError, match="RuntimeError"):
        detector.load()
    assert not detector.is_loaded
    assert list(temp.iterdir()) == []


def test_no_enabled_phrase_is_refused(models: Path) -> None:
    off = [replace(p, enabled=False) for p in BUILTIN_PHRASES.values()]
    with pytest.raises(VoiceInputError):
        SherpaWakeDetector(models, off).load()


def test_audio_is_validated(models: Path) -> None:
    detector = SherpaWakeDetector(models, phrases_from_config({}))
    with pytest.raises(VoiceBackendError):
        detector.process(b"\x00\x00")
    detector = _loaded(models)
    with pytest.raises(VoiceInputError):
        detector.process(b"\x00\x00\x00")
    assert detector.process(b"") is None


# A listener starts 0.6 s before a jump in loudness, so 1.2 s in it means 0.6 s of the call.
CALL = (1.2, 0.2)


def test_a_call_after_a_pause_is_reported_once(models: Path) -> None:
    detector = _loaded(models)
    detector._spotter.find_at = [CALL, CALL]
    assert _feed(detector, np.concatenate([_sound(1.0, 0.005), _sound(1.0, 0.2)])) == ["sam"]


def test_the_same_sound_inside_a_sentence_is_ignored(models: Path) -> None:
    detector = _loaded(models)
    _feed(detector, _sound(1.5, 0.2))
    detector._spotter.find_at = [(1.5, 0.2)]
    assert _feed(detector, _sound(1.0, 0.2)) == []
    assert detector._spotter.find_at == [], "the engine did report it"


@pytest.mark.parametrize("silence", [0.6, 1.4, 1.5, 3.0, 40.0])
def test_a_call_is_heard_after_any_silence(models: Path, silence: float) -> None:
    detector = _loaded(models)
    _feed(detector, _sound(3.0, 0.2))
    _feed(detector, _sound(silence, 0.005))
    detector._spotter.find_at = [CALL]
    assert _feed(detector, _sound(1.0, 0.2)) == ["sam"]


def test_silence_never_runs_the_model(models: Path) -> None:
    detector = _loaded(models)
    _feed(detector, np.zeros(10 * RATE, np.float32))
    assert detector._spotter.streams == 0
    _feed(detector, _sound(10, 0.005))
    assert detector._spotter.streams == 1, "only when the noise began"
    assert detector._listeners == []


def test_constant_changes_in_loudness_keep_the_work_limited(models: Path) -> None:
    detector = _loaded(models)
    for _ in range(100):
        _feed(detector, _sound(0.3, 0.2))
        _feed(detector, _sound(0.3, 0.002))
        assert len(detector._listeners) <= 4


def test_a_match_spread_over_many_seconds_is_ignored(models: Path) -> None:
    detector = _loaded(models)
    detector._spotter.find_at = [(1.2, 2.6)]
    assert _feed(detector, np.concatenate([_sound(1.0, 0.005), _sound(1.0, 0.2)])) == []


def test_only_three_seconds_of_audio_are_kept(models: Path) -> None:
    detector = _loaded(models)
    _feed(detector, _sound(10, 0.1))
    assert len(detector._history) == 3 * RATE
    detector.reset()
    assert detector._history is None
    assert detector._listeners == []


@pytest.mark.parametrize(
    ("room", "voice", "gain"),
    [
        (0.0001, 0.012, 8.3),  # A quiet laptop microphone.
        (0.0001, 0.001, 10.0),  # Never more than the limit.
        (0.0001, 0.2, 1.0),  # A loud voice stays as it is.
        (0.01, 0.012, 1.0),  # Noise must not be amplified.
        (0.0, 0.0, 10.0),
    ],
)
def test_only_a_quiet_voice_in_a_quiet_room_is_amplified(
    models: Path, room: float, voice: float, gain: float
) -> None:
    detector = _loaded(models)
    _feed(detector, np.concatenate([_sound(1.0, room), _sound(0.5, voice)]))
    assert detector._gain == pytest.approx(gain, rel=0.1)
    detector.reset()
    assert detector._gain == wake._MAX_GAIN


def test_the_start_of_a_loud_call_is_not_amplified(models: Path) -> None:
    detector = _loaded(models)
    _feed(detector, _sound(1.0, 0.0001))
    assert detector._gain == wake._MAX_GAIN
    sent: list[float] = []
    amplify = wake._amplify

    def watch(samples: Any, first: float, last: float) -> Any:
        sent.append(max(first, last))
        return amplify(samples, first, last)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wake, "_amplify", watch)
        _feed(detector, _sound(0.1, 0.4))
    assert sent
    assert max(sent) == 1.0


def test_amplified_sound_never_overflows() -> None:
    loud = wake._amplify(np.full(1600, 0.9, np.float32), 1.0, 10.0)
    assert loud.dtype == np.float32
    assert loud[0] == pytest.approx(0.9)
    assert loud.max() == 1.0


def test_a_call_right_after_the_microphone_opens_counts() -> None:
    assert _paused_before(_sound(0.6, 0.2), 1000)


@pytest.mark.parametrize(("before", "expected"), [(0.0, True), (0.04, True), (0.12, False)])
def test_pause_limit(before: float, expected: bool) -> None:
    history = np.concatenate([_sound(1.0, before), _sound(0.6, 0.2)])
    assert _paused_before(history, RATE) is expected


# Real model

real = pytest.mark.skipif(
    not os.environ.get("SAM_VOICE_MODELS"), reason="set SAM_VOICE_MODELS to the models folder"
)


@pytest.fixture(scope="module")
def spoken() -> dict[str, Any]:
    tts = KokoroTts(Path(os.environ["SAM_VOICE_MODELS"]) / "tts", voice="af_heart")
    if tts.missing():
        pytest.skip("voice packages or models are not installed")
    tts.load()
    said = {}
    for name, text in {
        "sam": "Sam",
        "hey_samriddhi": "हे समृद्धि",
        "talk": "Could you check whether the train is running late this evening?",
    }.items():
        clips = list(tts.synthesize(text))
        said[name] = _samples(AudioClip(b"".join(c.pcm for c in clips), clips[0].sample_rate))
    tts.unload()
    return said


@pytest.fixture()
def detector() -> SherpaWakeDetector:
    found = SherpaWakeDetector(
        Path(os.environ["SAM_VOICE_MODELS"]) / "wake", phrases_from_config({})
    )
    if found.missing():
        pytest.skip("the wake-word package or model is not installed")
    found.load()
    return found


@real
def test_real_model_hears_the_names_and_ignores_the_rest(
    detector: SherpaWakeDetector, spoken: dict[str, Any]
) -> None:
    gap = np.zeros(RATE, np.float32)
    assert _feed(detector, np.concatenate([gap, spoken["sam"], gap])) == ["sam"]
    assert _feed(detector, np.concatenate([spoken["hey_samriddhi"], gap])) == ["hey_samriddhi"]
    assert _feed(detector, np.concatenate([spoken["talk"], gap])) == []
    assert _feed(detector, np.zeros(5 * RATE, np.float32)) == []
    assert _feed(detector, _sound(5, 0.1)) == []


@real
@pytest.mark.parametrize("name", ["sam", "hey_samriddhi"])
def test_real_model_hears_a_quiet_microphone(
    detector: SherpaWakeDetector, spoken: dict[str, Any], name: str
) -> None:
    """One laptop delivered a voice at 1% of full scale, and every call was missed."""
    quiet = spoken[name] / max(map(wake._level, np.array_split(spoken[name], 10))) * 0.012
    room = _sound(1.0, 0.0001)
    assert _feed(detector, np.concatenate([room, quiet, room])) == [name]


@real
def test_real_model_works_with_uneven_blocks_and_reloading(
    detector: SherpaWakeDetector, spoken: dict[str, Any]
) -> None:
    pcm = _pcm(np.concatenate([np.zeros(RATE), spoken["sam"], np.zeros(RATE)]))
    for size in (2, 640, 7_000, len(pcm)):
        detector.unload()
        detector.load()
        if size == 2:
            assert detector.process(pcm[:2]) is None
            continue
        found = [detector.process(pcm[i : i + size]) for i in range(0, len(pcm), size)]
        assert [f for f in found if f] == ["sam"], size


@real
def test_real_model_is_not_deaf_after_silence_or_talk(
    detector: SherpaWakeDetector, spoken: dict[str, Any]
) -> None:
    """It once ignored every call that came more than three seconds after a reset."""
    for wait in (1.4, 3.0, 12.0):
        _feed(detector, np.concatenate([spoken["talk"], _sound(wait, 0.002)]))
        found = _feed(detector, np.concatenate([spoken["sam"], _sound(1.0, 0.002)]))
        assert found == ["sam"], wait


@real
def test_every_allowed_sound_exists_in_the_real_model() -> None:
    tokens = Path(os.environ["SAM_VOICE_MODELS"]) / "wake" / MODEL_ID / "tokens.txt"
    if not tokens.is_file():
        pytest.skip("the wake-word model is not installed")
    known = {line.split()[0] for line in tokens.read_text(encoding="utf-8").splitlines()}
    assert known >= SOUNDS
