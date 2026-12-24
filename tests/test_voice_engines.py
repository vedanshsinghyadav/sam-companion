"""Speech engine adapter tests. Real models are used only when SAM_VOICE_MODELS is set."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sam.voice.errors import VoiceBackendError, VoiceInputError
from sam.voice.interfaces import AudioClip, SpeechToText, TextToSpeech
from sam.voice.stt import FasterWhisperStt, _repeats
from sam.voice.tts import KokoroTts, PiperTts, split_text
from voice_fakes import SPOKEN, clip

HINDI = "नमस्ते, आप कैसे हैं?"


def test_adapters_follow_the_interfaces(tmp_path: Path) -> None:
    assert isinstance(FasterWhisperStt(tmp_path), SpeechToText)
    assert isinstance(KokoroTts(tmp_path), TextToSpeech)
    assert isinstance(PiperTts(tmp_path), TextToSpeech)


def test_missing_files_are_listed_without_loading(tmp_path: Path) -> None:
    stt = FasterWhisperStt(tmp_path, model="base")
    assert any("model.bin" in gap for gap in stt.missing())
    assert any("tokenizer.json" in gap for gap in stt.missing())
    assert any("voices-v1.0.bin" in gap for gap in KokoroTts(tmp_path).missing())
    assert any(".onnx.json" in gap for gap in PiperTts(tmp_path).missing())
    assert not stt.is_loaded


def test_using_an_unloaded_engine_is_refused(tmp_path: Path) -> None:
    with pytest.raises(VoiceBackendError):
        FasterWhisperStt(tmp_path).transcribe(clip())
    with pytest.raises(VoiceBackendError):
        list(KokoroTts(tmp_path).synthesize("hello"))


def test_text_is_split_by_sentence_and_language() -> None:
    assert split_text("Hello there. नमस्ते दोस्त।") == [
        [("en", "Hello there.")],
        [("hi", "नमस्ते दोस्त।")],
    ]
    assert split_text("मुझे project complete करना है") == [
        [("hi", "मुझे"), ("en", "project complete"), ("hi", "करना है")]
    ]
    assert split_text("2026 में") == [[("hi", "2026 में")]]
    assert split_text("42") == [[("en", "42")]]


def test_long_text_is_cut_into_short_pieces() -> None:
    pieces = split_text("word " * 500)
    assert len(pieces) > 5
    assert all(sum(len(words) for _, words in runs) <= 230 for runs in pieces)
    assert sum(len(words.split()) for runs in pieces for _, words in runs) == 500


@pytest.mark.parametrize("text", ["...", "🙂🙂", "?!"])
def test_text_without_words_is_refused(text: str) -> None:
    with pytest.raises(VoiceInputError, match="nothing to pronounce"):
        split_text(text)


def test_unsupported_letters_are_refused_without_repeating_them() -> None:
    with pytest.raises(VoiceInputError, match="cannot speak") as caught:
        split_text("hello こんにちは")
    assert "こ" not in str(caught.value)


class _FakeWhisper:
    created: list[dict[str, Any]] = []
    probs = [("ur", 0.6), ("hi", 0.3), ("en", 0.1)]
    error: Exception | None = None

    def __init__(self, path: str, **kwargs: Any) -> None:
        self.created.append({"path": path, **kwargs})

    def transcribe(self, samples: Any, **kwargs: Any) -> Any:
        if self.error:
            raise self.error
        self.created.append({"samples": samples, **kwargs})
        language, probability = (kwargs["language"], 1.0) if kwargs["language"] else self.probs[0]
        info = SimpleNamespace(
            language=language, language_probability=probability, all_language_probs=self.probs
        )
        return iter([SimpleNamespace(text=" नमस्ते "), SimpleNamespace(text=" दोस्त")]), info


@pytest.fixture()
def whisper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FasterWhisperStt:
    pytest.importorskip("numpy")
    fake = type("Fake", (_FakeWhisper,), {"created": []})
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=fake))
    stt = FasterWhisperStt(tmp_path, model="base")
    stt.fake = fake  # type: ignore[attr-defined]
    stt.load()
    monkeypatch.setattr(
        stt, "_speech_parts", lambda samples, _lang: [samples] if len(samples) else []
    )
    return stt


def test_whisper_never_downloads(whisper: FasterWhisperStt) -> None:
    whisper.load()
    assert len(whisper.fake.created) == 1
    assert whisper.fake.created[0]["local_files_only"] is True
    assert "faster-whisper-base" in whisper.fake.created[0]["path"]


def test_whisper_looks_at_little_more_than_the_speech(whisper: FasterWhisperStt) -> None:
    np = pytest.importorskip("numpy")
    seen: list[int] = []
    whisper.fake.encode = lambda _self, features: seen.append(features.shape[-1])
    transcribe = whisper.fake.transcribe

    def encoding(self: Any, samples: Any, **kwargs: Any) -> Any:
        self.encode(np.zeros((80, 3_000), dtype=np.float32))
        return transcribe(self, samples, **kwargs)

    whisper.fake.transcribe = encoding
    for seconds in (1.0, 5.0, 9.0, 60.0):
        whisper.transcribe(clip(seconds), language="en")
    assert seen == [1_000, 1_000, 1_400, 3_000]
    whisper._model.encode(np.zeros((80, 3_000)))
    assert seen[-1] == 3_000, "anything else sees everything"
    assert 1 <= whisper.fake.created[0]["cpu_threads"] <= 8


def test_a_repeated_text_is_recognized_again_with_the_full_window(
    whisper: FasterWhisperStt,
) -> None:
    windows: list[int] = []

    def transcribe(_self: Any, _samples: Any, **_kwargs: Any) -> Any:
        windows.append(whisper._window)
        text = "Tell me a joke. Tell me a joke." if len(windows) == 1 else "Tell me a joke."
        return iter([SimpleNamespace(text=text)]), SimpleNamespace(
            language="en", language_probability=1.0, all_language_probs=None
        )

    whisper.fake.transcribe = transcribe
    assert whisper.transcribe(clip(1.0)).text == "Tell me a joke."
    assert windows == [1_000, 3_000]


@pytest.mark.parametrize(
    ("text", "repeats"),
    [
        ("Tell me a joke. Tell me a joke.", True),
        ("एक कहानी सुनाओ, एक कहानी सुनाओ, एक कहानी", True),
        ("bye bye", False),
        ("no no no", False),
        ("Tell me a joke, tell me a story", False),
        ("Hello.", False),
        ("", False),
    ],
)
def test_repeated_texts_are_noticed(text: str, repeats: bool) -> None:
    assert _repeats(text) is repeats


def test_spoken_hindi_labelled_urdu_is_treated_as_hindi(whisper: FasterWhisperStt) -> None:
    result = whisper.transcribe(clip(1.0))
    assert (result.language, result.text) == ("hi", "नमस्ते दोस्त")
    assert result.language_probability == 0.3
    assert whisper.fake.created[-1]["language"] == "hi"


def test_each_part_gets_its_own_language(
    whisper: FasterWhisperStt, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = {1_000: [("en", 0.9)], 3_000: [("hi", 0.8)]}

    def parts(samples: Any, _language: str | None) -> list[Any]:
        return [samples[:1_000], samples[1_000:4_000]]

    real_transcribe = whisper.fake.transcribe

    def transcribe(self: Any, samples: Any, **kwargs: Any) -> Any:
        self.probs = answers[len(samples)]
        return real_transcribe(self, samples, **kwargs)

    monkeypatch.setattr(whisper, "_speech_parts", parts)
    monkeypatch.setattr(whisper.fake, "transcribe", transcribe)
    result = whisper.transcribe(clip(1.0))
    assert result.text == "नमस्ते दोस्त नमस्ते दोस्त"
    assert (result.language, result.language_probability) == ("hi", 0.8)


@pytest.mark.parametrize(
    ("heard", "language"),
    [
        ("Mera laptop bahut slow chal raha hai.", "hi"),
        ("Kal subah 7 baje, mujhe jaga dena.", "hi"),
        ("Meeting ka time batao", "hi"),
        ("Please remind me to call my mother tomorrow evening.", "en"),
        ("Open the main door, then go to the bank.", "en"),
        ("The band is here, a mere two of them, on par with us.", "en"),
    ],
)
def test_the_hinglish_model_runs_as_english_and_reports_what_was_spoken(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, heard: str, language: str
) -> None:
    pytest.importorskip("numpy")
    calls: list[dict[str, Any]] = []

    def transcribe(_samples: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return iter([SimpleNamespace(text=f" {heard}")]), None

    stt = FasterWhisperStt(tmp_path, model="hinglish")
    stt._model = SimpleNamespace(transcribe=transcribe)
    monkeypatch.setattr(stt, "_speech_parts", lambda samples, _lang: [samples])
    result = stt.transcribe(clip(1.0))
    assert (result.text, result.language) == (heard, language)
    assert calls[0]["language"] == "en"
    assert calls[0]["without_timestamps"] is True
    assert stt.transcribe(clip(1.0), language="hi").language == "hi"
    assert calls[1]["language"] == "en"


def test_the_hinglish_model_lists_its_own_files(tmp_path: Path) -> None:
    gaps = FasterWhisperStt(tmp_path, model="hinglish").missing()
    assert any("vocabulary.json" in gap for gap in gaps)
    assert not any("vocabulary.txt" in gap for gap in gaps)


@pytest.mark.parametrize(
    ("spans", "heard", "language", "expected"),
    [
        ([(0, 2)], [], None, [(0, 2)]),
        ([(0, 2), (2.4, 4)], ["hi", "hi"], None, [(0, 4)]),
        ([(0, 2), (2.4, 4)], ["en", "hi"], None, [(0, 2), (2.4, 4)]),
        ([(0, 2), (2.4, 4), (4.4, 6)], ["?", "hi", "en"], None, [(0, 4), (4.4, 6)]),
        ([(0, 2), (3.5, 5)], ["hi", "hi"], None, [(0, 2), (3.5, 5)]),
        ([(0, 6), (6.4, 11)], ["hi", "hi"], None, [(0, 6), (6.4, 11)]),
        ([(0, 2), (2.4, 4)], [], "en", [(0, 4)]),
    ],
    ids=["one", "same", "different", "unsure", "long pause", "too long", "chosen"],
)
def test_pieces_of_one_sentence_are_joined(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    spans: list[tuple[float, float]],
    heard: list[str],
    language: str | None,
    expected: list[tuple[float, float]],
) -> None:
    np = pytest.importorskip("numpy")
    stamps = [{"start": int(a * 16_000), "end": int(b * 16_000)} for a, b in spans]
    vad = SimpleNamespace(
        VadOptions=lambda **_: None, get_speech_timestamps=lambda *_: stamps
    )
    monkeypatch.setitem(sys.modules, "faster_whisper.vad", vad)
    probs = {"hi": [("ur", 0.5), ("hi", 0.3)], "en": [("en", 0.9)], "?": [("en", 0.4), ("hi", 0.2)]}
    answers = iter(heard)
    stt = FasterWhisperStt(tmp_path)
    stt._model = SimpleNamespace(detect_language=lambda _part: ("", 0.0, probs[next(answers)]))
    parts = stt._speech_parts(np.arange(12 * 16_000), language)
    assert [(p[0] / 16_000, (p[-1] + 1) / 16_000) for p in parts] == expected
    assert next(answers, None) is None


def test_silence_is_empty(whisper: FasterWhisperStt, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(whisper, "_speech_parts", lambda _samples, _lang: [])
    assert whisper.transcribe(clip(1.0)).is_empty


def test_chosen_language_and_other_sample_rates(whisper: FasterWhisperStt) -> None:
    result = whisper.transcribe(clip(1.0, rate=44_100), language="en")
    assert result.language == "en"
    assert len(whisper.fake.created[-1]["samples"]) == 16_000


def test_bad_audio_and_language_are_refused(whisper: FasterWhisperStt) -> None:
    for bad in (AudioClip(b"", 16_000), clip(0.1)):
        with pytest.raises(VoiceInputError, match="too short"):
            whisper.transcribe(bad)
    with pytest.raises(VoiceInputError, match="Unsupported"):
        whisper.transcribe(clip(), language="fr")


def test_engine_errors_do_not_leak_speech(whisper: FasterWhisperStt) -> None:
    whisper.fake.error = RuntimeError(SPOKEN)
    with pytest.raises(VoiceBackendError) as caught:
        whisper.transcribe(clip())
    assert SPOKEN not in str(caught.value)
    assert caught.value.__suppress_context__


def test_load_failure_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("no CUDA")

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=fail))
    stt = FasterWhisperStt(tmp_path, device="cuda")
    with pytest.raises(VoiceBackendError, match=r"voice\.stt\.device"):
        stt.load()
    assert not stt.is_loaded


def test_speech_errors_do_not_leak_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tts = KokoroTts(tmp_path)

    def fail(_runs: object) -> None:
        raise ValueError(SPOKEN)

    tts._engine = object()
    monkeypatch.setattr(tts, "_speak", fail)
    with pytest.raises(VoiceBackendError) as caught:
        list(tts.synthesize("hello"))
    assert SPOKEN not in str(caught.value)
    tts.unload()
    assert not tts.is_loaded


real = pytest.mark.skipif(
    not os.environ.get("SAM_VOICE_MODELS"), reason="set SAM_VOICE_MODELS to the models folder"
)


@real
@pytest.mark.parametrize("engine", ["kokoro", "piper"])
def test_real_voice_is_understood_by_real_recognition(engine: str) -> None:
    models = Path(os.environ["SAM_VOICE_MODELS"])
    tts = (KokoroTts if engine == "kokoro" else PiperTts)(models / "tts")
    stt = FasterWhisperStt(models / "stt", model="small")  # `base` writes Hindi as Urdu.
    if tts.missing() or stt.missing():
        pytest.skip("voice packages or models are not installed")
    tts.load()
    clips = list(tts.synthesize("नमस्ते दोस्त, आज मौसम अच्छा है।"))
    tts.unload()
    assert all(len(set(c.pcm)) > 10 for c in clips)
    stt.load()
    result = stt.transcribe(AudioClip(b"".join(c.pcm for c in clips), clips[0].sample_rate))
    stt.unload()
    assert result.language == "hi"
    assert "आज" in result.text
    assert "अच्छा" in result.text


@real
def test_real_hinglish_is_written_in_english_letters() -> None:
    models = Path(os.environ["SAM_VOICE_MODELS"])
    tts, stt = KokoroTts(models / "tts"), FasterWhisperStt(models / "stt", model="hinglish")
    if tts.missing() or stt.missing():
        pytest.skip("voice packages or models are not installed")
    tts.load()
    clips = list(tts.synthesize("मेरा laptop बहुत slow चल रहा है"))
    tts.unload()
    stt.load()
    result = stt.transcribe(AudioClip(b"".join(c.pcm for c in clips), clips[0].sample_rate))
    quiet = stt.transcribe(AudioClip(bytes(64_000), 16_000))
    stt.unload()
    assert "laptop" in result.text.lower()
    assert "slow" in result.text.lower()
    assert result.language == "hi"
    assert quiet.is_empty


@real
def test_real_recognition_stays_quiet_on_silence() -> None:
    stt = FasterWhisperStt(Path(os.environ["SAM_VOICE_MODELS"]) / "stt", model="base")
    if stt.missing():
        pytest.skip("voice packages or models are not installed")
    stt.load()
    assert stt.transcribe(AudioClip(bytes(64_000), 16_000), language="hi").is_empty
