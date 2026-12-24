"""Notice that the user speaks while SAM is speaking, without reacting to SAM's own voice.

The microphone also hears the speaker. There is no echo cancellation, so SAM compares: she
knows exactly what she plays and learns how loud it comes back. This works well with
headphones. With loud speakers she cannot hear a quieter user; see docs/V6_CONVERSATION_DESIGN.md.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Any

from sam.voice.interfaces import BYTES_PER_SAMPLE, AudioClip, WakeDetector

MODES = frozenset({"off", "wake_word", "speech"})

_FRAME_S = 0.1
_ECHO_TAIL_S = 0.6  # Sound may come back this much later, through buffers and the room.
_LEARN_S = 0.6  # Listening to SAM's own echo first; nobody can interrupt this early.
_ABOVE_ECHO = 2.5
_ABOVE_ROOM = 5.0
_MIN_LEVEL = 0.002
_NEEDED = 3  # Loud frames out of the last four: longer than a cough or a knock.
_KEEP_S = 1.5
_START_S = 0.7  # Covers the time until an interruption is noticed, and little of SAM's echo.


class BargeIn:
    """Lives for one spoken answer. `hear()` returns True once the user wants to talk."""

    def __init__(
        self,
        mode: str,
        *,
        sample_rate: int,
        detector: WakeDetector,
        find_speech: Callable[[AudioClip], list[tuple[float, float]]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._mode = mode
        self._rate = sample_rate
        self._detector = detector
        self._find_speech = find_speech
        self._clock = clock
        self._frame = int(_FRAME_S * sample_rate) * BYTES_PER_SAMPLE
        self._waiting = b""
        self._recent = bytearray()
        self._played: deque[tuple[float, float]] = deque()  # (time, loudness) of SAM's voice
        self._first_play: float | None = None
        self._ignore_phrase_until = float("-inf")
        self._heard_phrase = False
        self._echo = 0.0  # Loudness at the microphone for loudness 1 played.
        self._room = 1.0
        self._loud: deque[bool] = deque(maxlen=_NEEDED + 1)
        detector.reset()

    def playing(self, clip: AudioClip) -> None:
        """Call this right after `clip` started to play."""
        now = self._clock()
        if self._first_play is None:
            self._first_play = now
        samples = _floats(clip.pcm)
        size = max(1, int(_FRAME_S * clip.sample_rate))
        self._played.extend(
            (now + i / clip.sample_rate, _level(samples[i : i + size]))
            for i in range(0, len(samples), size)
        )
        if self._mode == "wake_word":
            says_phrase = self._says_phrase(samples, clip.sample_rate)
            # That used up the detector's memory, and the user may be in the middle of the
            # phrase right now, so it listens to the last moments again.
            again = self._detector.process(bytes(self._recent)) is not None
            if says_phrase:
                self._ignore_phrase_until = now + clip.duration_s + _ECHO_TAIL_S
            elif again and now > self._ignore_phrase_until + _KEEP_S:
                self._heard_phrase = True

    def _says_phrase(self, samples: Any, rate: int) -> bool:
        """SAM may say her own name, or a word that sounds like it."""
        import numpy as np

        count = int(len(samples) * self._rate / rate)
        same_rate = np.interp(np.arange(count) * rate / self._rate, range(len(samples)), samples)
        padded = np.concatenate([np.zeros(self._rate // 2), same_rate, np.zeros(self._rate // 2)])
        pcm = (np.clip(padded, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        self._detector.reset()
        found = [self._detector.process(pcm[i : i + self._frame]) for i in
                 range(0, len(pcm), self._frame)]
        self._detector.reset()
        return any(found)

    def hear(self, pcm: bytes) -> bool:
        """Feed microphone audio as it arrives."""
        self._recent += pcm
        del self._recent[: -int(_KEEP_S * self._rate) * BYTES_PER_SAMPLE]
        if self._mode == "wake_word":
            found = self._detector.process(pcm) is not None
            return self._heard_phrase or (found and self._clock() >= self._ignore_phrase_until)
        self._waiting += pcm
        heard = False
        while len(self._waiting) >= self._frame:
            frame, self._waiting = self._waiting[: self._frame], self._waiting[self._frame :]
            heard = self._is_loud_voice(_level(_floats(frame))) or heard
        return heard

    def start_of_speech(self) -> bytearray:
        """The newest audio, in which the user began to speak."""
        return self._recent[-int(_START_S * self._rate) * BYTES_PER_SAMPLE :]

    def _is_loud_voice(self, level: float) -> bool:
        now = self._clock()
        while self._played and self._played[0][0] < now - _ECHO_TAIL_S:
            self._played.popleft()
        own = max((loud for at, loud in self._played if at <= now), default=0.0)
        self._room = min(self._room, max(level, 1e-5))
        learning = self._first_play is None or now - self._first_play < _LEARN_S
        if own > 0.01 and (learning or level < 1.5 * self._echo * own):
            self._echo = max(self._echo, level / own)
        limit = max(_MIN_LEVEL, _ABOVE_ROOM * self._room, _ABOVE_ECHO * self._echo * own)
        self._loud.append(level > limit and not learning)
        if sum(self._loud) < _NEEDED:
            return False
        self._loud.clear()
        # Loud is not enough: a door or a keyboard is loud too.
        return bool(self._find_speech(AudioClip(bytes(self._recent), self._rate)))


def _floats(pcm: bytes) -> Any:
    import numpy as np

    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


def _level(samples: Any) -> float:
    import numpy as np

    return float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0
