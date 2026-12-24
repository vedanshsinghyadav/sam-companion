"""Offline speech-to-text with faster-whisper, loaded only when needed."""

from __future__ import annotations

import gc
import importlib.util
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sam.core.language import has_roman_hindi
from sam.voice.errors import VoiceBackendError, VoiceInputError
from sam.voice.interfaces import AudioClip, Transcript

WHISPER_RATE = 16_000
MIN_AUDIO_S = 0.3
SUPPORTED_LANGUAGES = ("hi", "en")
# All are required: faster-whisper would try to download a missing tokenizer.
_MODEL_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
_RAM_MB = {"base": 350, "small": 750, "hinglish": 1_650}  # Measured peaks, rounded up.
# This model writes Hindi, English, and mixed speech in English letters. It was trained
# with the language always set to English, so it cannot tell which one was spoken.
ROMAN_MODEL = "hinglish"
_ROMAN_MODEL_FILES = (*_MODEL_FILES[:3], "vocabulary.json", "preprocessor_config.json")
_DEFAULT_RAM_MB = 2_500
_MAX_PART_S = 10.0
_MAX_JOIN_GAP_S = 1.0
# Whisper always works through 30 s, mostly silence, and that is nearly all of its time. The
# rest may be cut off, but below about 10 s it begins to repeat sentences.
_FRAMES_PER_S = 100
_FULL_WINDOW = 30 * _FRAMES_PER_S
_MIN_WINDOW = 10 * _FRAMES_PER_S
_WINDOW_MARGIN = 5 * _FRAMES_PER_S
_MAX_THREADS = 8  # More were not faster on a processor with 24 cores.
_WORD_RE = re.compile(r"\w+")
_SURE = 0.5  # Below this, a short piece does not decide its own language.


class FasterWhisperStt:
    """Whisper speech recognition for Hindi and English, on the CPU by default."""

    def __init__(
        self,
        models_dir: Path,
        *,
        model: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.model_name = f"faster-whisper-{model}"
        self.required_ram_mb = _RAM_MB.get(model, _DEFAULT_RAM_MB)
        self._dir = models_dir / self.model_name
        self._roman = model == ROMAN_MODEL
        self._device = device
        self._compute_type = compute_type
        self._model: Any = None
        self._window = _FULL_WINDOW

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def missing(self) -> list[str]:
        gaps = [
            f"Python package {name}"
            for name in ("numpy", "faster_whisper")
            if importlib.util.find_spec(name) is None
        ]
        files = _ROMAN_MODEL_FILES if self._roman else _MODEL_FILES
        return gaps + [str(self._dir / f) for f in files if not (self._dir / f).is_file()]

    def load(self) -> None:
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel

            stt = self

            class ShortWindowModel(WhisperModel):  # type: ignore[misc]
                def encode(self, features: Any) -> Any:
                    return super().encode(features[..., : stt._window].copy(order="C"))

            self._model = ShortWindowModel(
                str(self._dir),
                device=self._device,
                compute_type=self._compute_type,
                cpu_threads=min(_MAX_THREADS, os.cpu_count() or 1),
                local_files_only=True,
            )
        except Exception as exc:
            raise VoiceBackendError(
                f"The speech model '{self.model_name}' could not be loaded "
                f"({type(exc).__name__}). Check voice.stt.device and voice.stt.compute_type."
            ) from exc

    def unload(self) -> None:
        self._model = None
        gc.collect()

    def _speech_parts(self, samples: Any, language: str | None = None) -> list[Any]:
        """Cut the recording at pauses, drop silence, and join what belongs together.

        Whisper invents words in silence, cuts off or repeats long Hindi, and uses one
        language per call. Short parts avoid all three. But a sentence cut at every small
        pause loses its context, so neighbours are joined unless their languages differ.
        """
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        options = VadOptions(
            min_speech_duration_ms=250,
            max_speech_duration_s=_MAX_PART_S,
            min_silence_duration_ms=300,
            speech_pad_ms=150,
        )
        spans = [(p["start"], p["end"]) for p in get_speech_timestamps(samples, options)]
        if len(spans) < 2:
            return [samples[start:end] for start, end in spans]
        joined: list[tuple[int, int, str | None]] = []
        for start, end in spans:
            spoken = language or self._sure_language(samples[start:end])
            if joined:
                first, last, before = joined[-1]
                if (
                    start - last <= _MAX_JOIN_GAP_S * WHISPER_RATE
                    and end - first <= _MAX_PART_S * WHISPER_RATE
                    and (spoken is None or before is None or spoken == before)
                ):
                    joined[-1] = (first, end, before or spoken)
                    continue
            joined.append((start, end, spoken))
        return [samples[start:end] for start, end, _ in joined]

    def _sure_language(self, samples: Any) -> str | None:
        with self._short_window(samples):
            probs = dict(self._model.detect_language(samples)[2])
        # Whisper often labels spoken Hindi as Urdu.
        scores = {"en": probs.get("en", 0.0), "hi": probs.get("hi", 0.0) + probs.get("ur", 0.0)}
        best = max(scores, key=lambda code: scores[code])
        return best if scores[best] >= _SURE else None

    def find_speech(self, clip: AudioClip) -> list[tuple[float, float]]:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        options = VadOptions(
            min_speech_duration_ms=200, min_silence_duration_ms=300, speech_pad_ms=0
        )
        return [
            (p["start"] / WHISPER_RATE, p["end"] / WHISPER_RATE)
            for p in get_speech_timestamps(_samples(clip), options)
        ]

    def _run(self, samples: Any, language: str | None) -> tuple[Any, Any]:
        return self._model.transcribe(
            samples,
            language=language,
            condition_on_previous_text=False,
            beam_size=5,
            temperature=0.0,  # Retries took longer and did not improve Hindi.
            without_timestamps=self._roman,
        )

    @contextmanager
    def _short_window(self, samples: Any) -> Iterator[None]:
        frames = len(samples) * _FRAMES_PER_S // WHISPER_RATE + _WINDOW_MARGIN
        self._window = min(_FULL_WINDOW, max(_MIN_WINDOW, frames))
        try:
            yield
        finally:
            self._window = _FULL_WINDOW

    def _recognize(self, samples: Any, language: str | None) -> tuple[str, str, float]:
        """Recognize one part, looking at little more than the part itself."""
        with self._short_window(samples):
            result = self._recognize_window(samples, language)
        return self._recognize_window(samples, language) if _repeats(result[0]) else result

    def _recognize_window(self, samples: Any, language: str | None) -> tuple[str, str, float]:
        if self._roman:
            segments, _ = self._run(samples, "en")
            text = " ".join(s.text.strip() for s in segments).strip()
            return text, language or _roman_language(text), 0.0  # No probability is known.
        segments, info = self._run(samples, language)
        chosen, probability = info.language, info.language_probability
        if language is None and chosen not in SUPPORTED_LANGUAGES:
            # Whisper often labels spoken Hindi as Urdu. Nothing is decoded until
            # `segments` is read, so starting again costs little.
            probs = dict(info.all_language_probs or [])
            chosen = max(SUPPORTED_LANGUAGES, key=lambda code: probs.get(code, 0.0))
            probability = probs.get(chosen, 0.0)
            segments, _ = self._run(samples, chosen)
        return " ".join(s.text.strip() for s in segments).strip(), chosen, float(probability)

    def transcribe(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        """Recognize speech. `language` in the result is the one spoken for longest."""
        if language is not None and language not in SUPPORTED_LANGUAGES:
            raise VoiceInputError(f"Unsupported speech language '{language}'.")
        if clip.duration_s < MIN_AUDIO_S:
            raise VoiceInputError("The recording is too short.")
        if self._model is None:
            raise VoiceBackendError("The speech model is not loaded.")

        started = time.perf_counter()
        samples = _samples(clip)
        texts: list[str] = []
        spoken = dict.fromkeys(SUPPORTED_LANGUAGES, 0)
        confidence = dict.fromkeys(SUPPORTED_LANGUAGES, 0.0)
        try:
            # The Hinglish model needs no cut between languages, so everything may be joined.
            for part in self._speech_parts(samples, "en" if self._roman else language):
                text, chosen, probability = self._recognize(part, language)
                texts.append(text)
                spoken[chosen] += len(part)
                confidence[chosen] += probability * len(part)
        except Exception as exc:
            # `from None`: engine errors may hold parts of what was said.
            raise VoiceBackendError(f"Speech recognition failed ({type(exc).__name__}).") from None
        main = max(SUPPORTED_LANGUAGES, key=lambda code: spoken[code])
        return Transcript(
            text=" ".join(text for text in texts if text),
            language=language or main,
            language_probability=round(confidence[main] / spoken[main], 3) if spoken[main] else 0.0,
            audio_seconds=round(clip.duration_s, 2),
            elapsed_seconds=round(time.perf_counter() - started, 2),
            model=self.model_name,
        )


def _repeats(text: str) -> bool:
    """True if the whole text is one phrase of two or more words, said again and again."""
    words = _WORD_RE.findall(text.lower())
    return any(
        all(word == words[i % size] for i, word in enumerate(words))
        for size in range(2, len(words) // 2 + 1)
    )


def _roman_language(text: str) -> str:
    """Guess whether text in English letters is Hindi, so that SAM can answer in kind."""
    return "hi" if has_roman_hindi(text) else "en"


def _samples(clip: AudioClip) -> Any:
    import numpy as np

    samples = np.frombuffer(clip.pcm, dtype="<i2").astype(np.float32) / 32768.0
    if clip.sample_rate != WHISPER_RATE:
        samples = _resample(samples, clip.sample_rate, WHISPER_RATE)
    return samples


def _resample(samples: Any, source_rate: int, target_rate: int) -> Any:
    """Linear resampling; averages first when shrinking so high tones do not fold back."""
    import numpy as np

    if source_rate > target_rate:
        width = max(1, round(source_rate / target_rate))
        samples = np.convolve(samples, np.ones(width, dtype=np.float32) / width, mode="same")
    count = int(len(samples) * target_rate / source_rate)
    positions = np.arange(count) * (source_rate / target_rate)
    return np.interp(positions, np.arange(len(samples)), samples).astype(np.float32)
