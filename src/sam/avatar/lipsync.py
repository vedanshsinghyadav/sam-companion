"""Mouth movement from the sound that is playing. Needs no speech model and no text.

Loudness opens the mouth. How sharp the sound is tells hisses ("s") and bright vowels ("ee")
from dark ones ("oo"). This is a rough guess that works the same for every language; it does
not know which letter is spoken.
"""

from __future__ import annotations

import sys
from array import array
from math import sqrt

from sam.voice.interfaces import AudioClip

CLOSED = (0.0, 0.0, 0.0)
_WINDOW_S = 0.045
_STEP = 4  # Every fourth sample is enough.
_SILENCE = 0.12  # Below this part of the usual loudness the mouth is closed.


class Mouth:
    """The mouth during one clip."""

    def __init__(self, clip: AudioClip, start_s: float) -> None:
        self.start_s = start_s
        self.end_s = start_s + clip.duration_s
        self._rate = clip.sample_rate
        self._samples = array("h", clip.pcm[: len(clip.pcm) // 2 * 2])
        if sys.byteorder == "big":
            self._samples.byteswap()
        self._usual = _usual_loudness(self._samples)

    def at(self, now: float) -> tuple[float, float, float]:
        """How far the mouth is open, wide, and round at this moment, each from 0 to 1."""
        if not self.start_s <= now < self.end_s or self._usual <= 0:
            return CLOSED
        middle = int((now - self.start_s) * self._rate)
        half = max(_STEP, int(_WINDOW_S * self._rate / 2))
        first, last = max(0, middle - half), min(len(self._samples) - 1, middle + half)
        here = self._samples[first:last:_STEP]
        after = self._samples[first + 1 : last + 1 : _STEP]
        if not here:
            return CLOSED
        power = sum(v * v for v in here) / len(here)
        loud = sqrt(power) / self._usual
        if loud < _SILENCE:
            return CLOSED
        change = sum((a - b) ** 2 for a, b in zip(here, after, strict=True)) / len(here)
        # Independent of the sample rate: about 0.1 for "oo", 0.4 for "ee", above 1 for "s".
        sharp = sqrt(change / power) * self._rate / 24_000
        opened = min(1.0, (loud - _SILENCE) * 0.75)
        if sharp > 0.8:
            return opened * 0.35, 0.5, 0.0
        wide = min(1.0, max(0.0, (sharp - 0.2) * 2.5))
        dark = min(1.0, max(0.0, (0.16 - sharp) * 8))
        return opened * (1 - 0.35 * wide), wide * 0.7, dark * 0.8


def _usual_loudness(samples: array[int]) -> float:
    """Return the typical loudness of the parts that are not silent."""
    some = samples[::16]
    if not some:
        return 0.0
    gate = max(abs(v) for v in some) * 0.05
    loud = [v * v for v in some if abs(v) > gate]
    return sqrt(sum(loud) / len(loud)) if loud and gate > 5 else 0.0
