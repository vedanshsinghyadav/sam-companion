"""Offline text-to-speech engines (Kokoro and Piper), loaded only when needed."""

from __future__ import annotations

import gc
import importlib.util
import logging
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sam.voice.errors import VoiceBackendError, VoiceInputError
from sam.voice.interfaces import AudioClip

_SENTENCE_END_RE = re.compile(r"(?<=[.!?।॥])\s+")
_WORD_RE = re.compile(r"\S+")
_MAX_PIECE_CHARS = 220


def _script(char: str) -> str | None:
    """Return `hi` for Devanagari, `en` for Latin, None for neutral characters."""
    if "\u0900" <= char <= "\u097f":
        return None if char in "।॥" else "hi"
    if not char.isalpha():
        return None
    if unicodedata.name(char, "").startswith("LATIN"):
        return "en"
    raise VoiceInputError(
        "This text contains letters that SAM cannot speak yet. "
        "Only Hindi (Devanagari) and Latin letters are supported."
    )


def split_text(text: str) -> list[list[tuple[str, str]]]:
    """Split text into short pieces, each a list of `(language, words)` runs.

    Hindi and English words in one sentence need different pronunciation rules. Short
    pieces let speech start sooner and stop faster.
    """
    pieces: list[list[tuple[str, str]]] = []
    for sentence in _SENTENCE_END_RE.split(text.strip()):
        runs: list[tuple[str, str]] = []
        size = 0
        for word in _WORD_RE.findall(sentence):
            scripts = [s for s in map(_script, word) if s]
            language = scripts[0] if scripts else (runs[-1][0] if runs else "")
            if runs and size + len(word) > _MAX_PIECE_CHARS:
                pieces.append(runs)
                runs, size = [], 0
            if runs and runs[-1][0] in (language, ""):
                runs[-1] = (language, f"{runs[-1][1]} {word}")
            else:
                runs.append((language, word))
            size += len(word) + 1
        if runs:
            pieces.append(runs)
    pieces = [[(lang or "en", words) for lang, words in runs] for runs in pieces]
    if not any(char.isalnum() for runs in pieces for _, words in runs for char in words):
        raise VoiceInputError("There is nothing to pronounce in this text.")
    return [r for r in pieces if any(c.isalnum() for _, words in r for c in words)]


class _LocalTts:
    """Shared lifecycle for engines that read local files."""

    model_name = ""
    required_ram_mb = 0
    _packages: tuple[str, ...] = ()

    def __init__(self, files: tuple[Path, ...], *, voice: str, speed: float) -> None:
        self._files = files
        self._voice = voice
        self._speed = speed
        self._engine: Any = None

    @property
    def is_loaded(self) -> bool:
        return self._engine is not None

    def missing(self) -> list[str]:
        gaps = [
            f"Python package {name}"
            for name in self._packages
            if importlib.util.find_spec(name) is None
        ]
        return gaps + [str(path) for path in self._files if not path.is_file()]

    def _create(self) -> Any:
        raise NotImplementedError

    def _speak(self, runs: list[tuple[str, str]], speed: float) -> AudioClip:
        raise NotImplementedError

    def load(self) -> None:
        if self._engine is not None:
            return
        try:
            self._engine = self._create()
        except VoiceInputError:
            raise
        except Exception as exc:
            raise VoiceBackendError(
                f"The voice '{self.model_name}' could not be loaded ({type(exc).__name__})."
            ) from exc

    def unload(self) -> None:
        self._engine = None
        gc.collect()

    def synthesize(self, text: str, *, pace: float = 1.0) -> Iterator[AudioClip]:
        if self._engine is None:
            raise VoiceBackendError("The voice model is not loaded.")
        speed = min(2.0, max(0.5, self._speed * pace))  # What the engines can do.
        for runs in split_text(text):
            try:
                clip = self._speak(runs, speed)
            except Exception as exc:
                # `from None`: engine errors can repeat the private text.
                raise VoiceBackendError(
                    f"Speech generation failed ({type(exc).__name__})."
                ) from None
            yield clip


class KokoroTts(_LocalTts):
    """Kokoro voices. The same voice speaks Hindi and English words."""

    required_ram_mb = 750
    _packages = ("numpy", "kokoro_onnx")
    _LANGUAGES = {"hi": "hi", "en": "en-us"}

    def __init__(self, models_dir: Path, *, voice: str = "hf_alpha", speed: float = 1.0) -> None:
        folder = models_dir / "kokoro"
        super().__init__(
            (folder / "kokoro-v1.0.onnx", folder / "voices-v1.0.bin"), voice=voice, speed=speed
        )
        self.model_name = f"kokoro/{voice}"

    def _create(self) -> Any:
        from kokoro_onnx import Kokoro

        # Its debug log prints what is being spoken; an environment variable could turn it on.
        logging.getLogger("kokoro_onnx").setLevel(logging.WARNING)
        engine = Kokoro(str(self._files[0]), str(self._files[1]))
        if self._voice not in engine.get_voices():
            raise VoiceInputError(f"Kokoro has no voice named '{self._voice}'.")
        return engine

    def _speak(self, runs: list[tuple[str, str]], speed: float) -> AudioClip:
        phonemes = " ".join(
            self._engine.tokenizer.phonemize(words, self._LANGUAGES[language])
            for language, words in runs
        )
        samples, rate = self._engine.create(
            phonemes, voice=self._voice, speed=speed, is_phonemes=True
        )
        return AudioClip(_to_pcm(samples), int(rate))


class PiperTts(_LocalTts):
    """Piper voices. Each voice is trained for one language."""

    required_ram_mb = 300
    _packages = ("numpy", "piper_tts")

    def __init__(
        self, models_dir: Path, *, voice: str = "hi_IN-priyamvada-medium", speed: float = 1.0
    ) -> None:
        model = models_dir / "piper" / f"{voice}.onnx"
        super().__init__((model, Path(f"{model}.json")), voice=voice, speed=speed)
        self.model_name = f"piper/{voice}"

    def _create(self) -> Any:
        from piper_tts import PiperVoice

        return PiperVoice.load(str(self._files[0]), config_path=str(self._files[1]))

    def _speak(self, runs: list[tuple[str, str]], speed: float) -> AudioClip:
        from piper_tts import SynthesisConfig

        text = " ".join(words for _, words in runs)
        chunks = list(
            self._engine.synthesize(text, SynthesisConfig(length_scale=1.0 / speed))
        )
        return AudioClip(
            b"".join(c.audio_int16_bytes for c in chunks), int(chunks[0].sample_rate)
        )


def _to_pcm(samples: Any) -> bytes:
    import numpy as np

    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
