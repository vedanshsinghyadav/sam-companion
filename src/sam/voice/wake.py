"""Offline wake-phrase detection with sherpa-onnx keyword spotting.

The engine looks only for the sounds of the enabled phrases. It does not transcribe other
speech, and it is not speaker recognition: anyone who says the phrase can wake SAM.
"""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sam.voice.errors import VoiceBackendError, VoiceInputError
from sam.voice.interfaces import BYTES_PER_SAMPLE
from sam.voice.phrases import LEXICON, MODEL_ID, WakePhrase, usable_phrases

WAKE_RATE = 16_000
_ENCODER = "encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
_DECODER = "decoder-epoch-13-avg-2-chunk-8-left-64.onnx"
_JOINER = "joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
_TOKENS = "tokens.txt"
# Pinned, so a changed or swapped model file is refused instead of being run.
MODEL_FILES = {
    _ENCODER: "2ca84d6bfe73e1ea3c9c49f600f7cad1c9ddd423c53c906b8bfe802444dd78d5",
    _DECODER: "63a22dd60f40fff082ac3e09afa507f6787da36df76ded2fbe145fa233e22c21",
    _JOINER: "190d4067b4cc20b72a42a1916e69d92052000fb7051a427ebb1bc72a69207dc1",
    _TOKENS: "2d3f32311f9b692b964da3c90e830258d3e78e013cb0c992dbfb15cd5a1a71b0",
    LEXICON: "f7000ec3a90544c0c7c16090d8951779c2b322e14dad5006290f498567d439ea",
}
# People pause before calling a name. Just before a real call it is much quieter than the
# call itself; inside a sentence it is not. Measured in docs/V5_WAKE_WORD_DESIGN.md.
PAUSE_RATIO = 0.4
_PAUSE_FROM_S, _PAUSE_TO_S = 0.5, 0.2  # Before the first sound; the engine reports it late.
_REPORT_DELAY_S = 0.4  # From the last sound of a phrase to the engine reporting it.
_MAX_PHRASE_S = 2.5
_HISTORY_S = 3.0

# The engine restarts itself after every 1.5 s of silence and loses a phrase that starts at
# that moment. So every jump in loudness gets its own short-lived listener, which first hears
# the audio from just before the jump. In a quiet room the model does not run at all.
_ONSET_RATIO = 0.5
_REPLAY_S = 0.6
_LISTENER_S = 3.0
_ONSET_GAP_S = 0.3
_MAX_LISTENERS = 4
_FRAME = WAKE_RATE // 10

# Many laptop microphones deliver a voice far quieter than the speech the model learned from.
# Only the model's copy of the sound is amplified, so that its loudest recent frame gets near
# the target level. Loud voices stay unchanged, because clipping them hides the phrase, and
# so does a noisy room, because amplified noise hides it too.
_TARGET_LEVEL = 0.1
_MAX_BACKGROUND = 0.003
_MAX_GAIN = 10.0


def _level(samples: Any) -> float:
    import numpy as np

    return float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0


def _amplify(samples: Any, first: float, last: float) -> Any:
    """Amplify with a gain that moves smoothly from `first` to `last`, without overflow."""
    import numpy as np

    gain = np.linspace(first, last, len(samples), dtype=np.float32)
    return np.clip(samples * gain, -1.0, 1.0)


def _before(history: Any, start: int) -> float:
    """Loudness just before sample `start`; 0 right after the microphone opened."""
    first, last = (max(0, start - int(s * WAKE_RATE)) for s in (_PAUSE_FROM_S, _PAUSE_TO_S))
    return _level(history[first:last])


def _paused_before(history: Any, start: int) -> bool:
    """Compare loudness before a phrase with the loudest tenth of a second in it."""
    phrase = history[start:]
    frames = (phrase[i : i + _FRAME] for i in range(0, len(phrase), _FRAME // 2))
    return _before(history, start) < PAUSE_RATIO * max(map(_level, frames), default=0.0)


@dataclass(slots=True)
class _Listener:
    stream: Any
    age: int = 0  # Samples heard since it was started.


class SherpaWakeDetector:
    """Runs a 3-million-parameter keyword model on one CPU thread. Never uses the GPU."""

    model_name = MODEL_ID
    required_ram_mb = 150

    def __init__(self, models_dir: Path, phrases: Iterable[WakePhrase]) -> None:
        self._dir = models_dir / MODEL_ID
        self.phrases, self.problems = usable_phrases(phrases)
        self._spotter: Any = None
        self.reset()

    @property
    def is_loaded(self) -> bool:
        return self._spotter is not None

    def missing(self) -> list[str]:
        gaps = [
            f"Python package {name}"
            for name in ("numpy", "sherpa_onnx")
            if importlib.util.find_spec(name) is None
        ]
        return gaps + [str(self._dir / f) for f in MODEL_FILES if not (self._dir / f).is_file()]

    def _verify_files(self) -> None:
        for name, expected in MODEL_FILES.items():
            if hashlib.sha256((self._dir / name).read_bytes()).hexdigest() != expected:
                raise VoiceBackendError(
                    f"The wake-word file '{name}' is damaged or was changed, so SAM did not "
                    "load it. Run: python tools/get_voice_models.py wake-word"
                )

    def load(self) -> None:
        if self._spotter is not None:
            return
        if not self.phrases:
            raise VoiceInputError(
                "No usable wake phrase is enabled. See: sam voice wake list"
            )
        self._verify_files()
        lines = [
            f"{sounds} :{phrase.boost:g} #{phrase.threshold:g} @{phrase.phrase_id}"
            for phrase in self.phrases
            for sounds in phrase.sounds
        ]
        keywords: Path | None = None
        try:
            import sherpa_onnx

            # The engine accepts phrases only as a file; it reads the file once, right here.
            with tempfile.NamedTemporaryFile(
                "w", suffix=".txt", encoding="utf-8", newline="\n", delete=False
            ) as handle:
                keywords = Path(handle.name)
                handle.write("\n".join(lines) + "\n")
            self._spotter = sherpa_onnx.KeywordSpotter(
                tokens=str(self._dir / _TOKENS),
                encoder=str(self._dir / _ENCODER),
                decoder=str(self._dir / _DECODER),
                joiner=str(self._dir / _JOINER),
                keywords_file=str(keywords),
                num_threads=1,
                provider="cpu",
            )
        except Exception as exc:
            self.unload()
            raise VoiceBackendError(
                f"The wake-word model could not be loaded ({type(exc).__name__})."
            ) from exc
        finally:
            if keywords is not None:
                keywords.unlink(missing_ok=True)

    def unload(self) -> None:
        self.reset()
        self._spotter = None
        gc.collect()

    def reset(self) -> None:
        self._pending = b""
        self._history: Any = None
        self._listeners: list[_Listener] = []
        self._since_onset = 0
        self._gain = _MAX_GAIN

    def process(self, pcm: bytes) -> str | None:
        if self._spotter is None:
            raise VoiceBackendError("The wake-word model is not loaded.")
        if len(pcm) % BYTES_PER_SAMPLE:
            raise VoiceInputError("Wake-word audio must be 16-bit mono.")
        import numpy as np

        audio = self._pending + pcm
        size = _FRAME * BYTES_PER_SAMPLE
        whole = len(audio) - len(audio) % size
        self._pending = audio[whole:]
        heard = None
        for at in range(0, whole, size):
            frame = np.frombuffer(audio, dtype="<i2", count=_FRAME, offset=at)
            heard = self._process_frame(frame.astype(np.float32) / 32768.0) or heard
        return heard

    def _process_frame(self, frame: Any) -> str | None:
        import numpy as np

        earlier = frame[:0] if self._history is None else self._history
        self._history = np.concatenate([earlier, frame])[-int(_HISTORY_S * WAKE_RATE) :]
        self._since_onset += len(frame)
        previous, self._gain = self._gain, self._choose_gain()
        # Rise slowly, but drop at once, or the start of a loud call would be distorted.
        previous = min(previous, self._gain)
        if self._is_onset(frame):
            self._since_onset = 0
            fresh = _Listener(self._spotter.create_stream())
            replay = earlier[-int(_REPLAY_S * WAKE_RATE) :]
            fresh.stream.accept_waveform(WAKE_RATE, _amplify(replay, previous, previous))
            self._listeners = [*self._listeners, fresh][-_MAX_LISTENERS:]
        louder = _amplify(frame, previous, self._gain)
        for listener in list(self._listeners):
            listener.stream.accept_waveform(WAKE_RATE, louder)
            listener.age += len(frame)
            result = self._decode(listener.stream)
            if result is not None:
                self._listeners.remove(listener)
                if self._is_call(result):
                    # Forget the phrase, so that it cannot be reported again.
                    self._listeners, self._history = [], None
                    return str(result.keyword).strip()
            elif listener.age >= _LISTENER_S * WAKE_RATE:
                self._listeners.remove(listener)
        return None

    def _choose_gain(self) -> float:
        """Amplify quiet sound, measured by the frames of the last few seconds."""
        starts = range(0, len(self._history), _FRAME)
        levels = [max(_level(self._history[i : i + _FRAME]), 1e-9) for i in starts]
        wanted = min(_TARGET_LEVEL / max(levels), _MAX_BACKGROUND / min(levels))
        return min(_MAX_GAIN, max(1.0, wanted))

    def _is_onset(self, frame: Any) -> bool:
        start = len(self._history) - len(frame)
        waited = self._since_onset >= _ONSET_GAP_S * WAKE_RATE or not self._listeners
        return waited and _before(self._history, start) < _ONSET_RATIO * _level(frame)

    def _decode(self, stream: Any) -> Any:
        """Run the model on the new audio; return its result if a phrase was found."""
        while self._spotter.is_ready(stream):
            self._spotter.decode_stream(stream)
            # Reading the result clears it, so take the phrase and its timing together.
            result = self._spotter.keyword_spotter.get_result(stream)
            if result.keyword.strip():
                return result
        return None

    def _is_call(self, result: Any) -> bool:
        # Only differences between times are safe to use: the engine restarts its clock.
        times = result.timestamps or [0.0]
        length_s = times[-1] - times[0]
        start = len(self._history) - int((length_s + _REPORT_DELAY_S) * WAKE_RATE)
        return length_s <= _MAX_PHRASE_S and _paused_before(self._history, max(0, start))
