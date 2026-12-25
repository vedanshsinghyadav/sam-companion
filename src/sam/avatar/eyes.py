"""Blinks and glances at irregular moments, so that they do not look like a machine."""

from __future__ import annotations

import random

_CLOSE_S, _OPEN_S = 0.07, 0.13
BLINK_S = _CLOSE_S + _OPEN_S
BLINK_EVERY_S = (2.4, 6.5)
_TWICE = 0.12  # How often a blink is followed by another one.
GLANCE_EVERY_S = (1.6, 5.0)


class Blinker:
    def __init__(self, rng: random.Random, now: float) -> None:
        self._rng = rng
        self.next_s = now + rng.uniform(*BLINK_EVERY_S)

    def closed(self, now: float) -> float:
        """How far the eyes are closed by blinking, from 0 to 1."""
        age = now - self.next_s
        if age < 0:
            return 0.0
        if age >= BLINK_S:
            again = self._rng.random() < _TWICE
            self.next_s = now + (0.1 if again else self._rng.uniform(*BLINK_EVERY_S))
            return 0.0
        return age / _CLOSE_S if age < _CLOSE_S else 1 - (age - _CLOSE_S) / _OPEN_S


class Gaze:
    """Where the eyes look. `attentive` keeps them near the user."""

    def __init__(self, rng: random.Random, now: float) -> None:
        self._rng = rng
        self.next_s = now + rng.uniform(*GLANCE_EVERY_S)
        self._target = (0.0, 0.0)
        self._attentive = False

    def target(self, now: float, *, attentive: bool) -> tuple[float, float]:
        if attentive and not self._attentive:
            self._target = (0.0, 0.0)
        self._attentive = attentive
        if now >= self.next_s:
            self.next_s = now + self._rng.uniform(*GLANCE_EVERY_S)
            reach = 0.12 if attentive else 0.6
            # Every glance away is followed by a look at the user.
            away = self._target == (0.0, 0.0)
            self._target = (
                (self._rng.uniform(-reach, reach), self._rng.uniform(-reach / 2, reach / 2))
                if away
                else (0.0, 0.0)
            )
        return self._target
