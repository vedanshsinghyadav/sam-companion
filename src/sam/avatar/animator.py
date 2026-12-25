"""Turns states, feelings, and sound into the pose of this moment. Knows no window."""

from __future__ import annotations

import math
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from sam.avatar.expressions import (
    FACES,
    INTENSITY,
    STATE_SIGNS,
    AvatarState,
    Expression,
    shown,
)
from sam.avatar.eyes import BLINK_S, Blinker, Gaze
from sam.avatar.lipsync import CLOSED, Mouth
from sam.avatar.pose import CONTROLS, limited
from sam.voice.interfaces import AudioClip

STARTLED_S = 0.7
LOOK_SHOWN_S = 2.0  # A picture takes less time than an eye needs to notice the sign.
FEELING_LASTS_S = 90.0  # Without anything new.
FEELING_AFTER_TALK_S = 8.0
# Sound is heard this long after `Speaker.play` returns: measured as 0.21 to 0.24 s, minus the
# time a picture needs to reach the screen. Wireless headphones add more that nobody reports.
SOUND_DELAY_S = 0.2

_FACE_S = 0.13  # A new expression is nearly there after three times this.
_EYES_S = 0.045
_MOUTH_S = 0.035
_HEAD_S = 0.3
_PACE = {"gaze_x": _EYES_S, "gaze_y": _EYES_S, "mouth_open": _MOUTH_S, "mouth_wide": _MOUTH_S,
         "mouth_round": _MOUTH_S, "turn": _HEAD_S, "tilt": _HEAD_S, "nod": _HEAD_S}  # fmt: skip
_STILL = 0.004
_FAST_S = 1 / 30
_THINKING_GAZE = (-0.65, -0.75)


@dataclass(frozen=True, slots=True)
class AnimationSettings:
    animation: bool = True  # False: the face changes, but nothing moves.
    idle_motion: bool = True  # Breathing and a slight sway.
    lip_sync: bool = True
    intensity: str = "balanced"
    saver: bool = False  # Fewer pictures per second and no idle motion.


class Animator:
    """Safe to use from several threads. Every method returns at once."""

    def __init__(
        self,
        settings: AnimationSettings,
        *,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings
        self._clock = clock
        self._lock = threading.Lock()
        # Not for security: only when to blink.
        self._rng = rng or random.Random()  # noqa: S311  # nosec B311
        now = clock()
        self._state = AvatarState.IDLE
        self._microphone = False
        self._looking = False
        self._looked_until = -math.inf
        self._startled_until = -math.inf
        self._feeling = Expression.NEUTRAL
        self._feeling_until = -math.inf
        self._mouth: Mouth | None = None
        self._blinker = Blinker(self._rng, now)
        self._gaze = Gaze(self._rng, now)
        self._phase = self._rng.uniform(0, 100)
        self._last = now
        self._values = limited(FACES[Expression.NEUTRAL])
        self._moving = 0.0  # Seconds until the next step of a movement; 0 means none.

    # What happens

    def set_state(self, state: AvatarState, *, microphone: bool = False) -> None:
        """Show what SAM is doing. `microphone` is True while the microphone is open."""
        if state is AvatarState.INTERRUPTED:
            raise ValueError("Use interrupt(): it is a reaction, not a state of its own.")
        with self._lock:
            now = self._clock()
            if state is not AvatarState.SPEAKING:
                self._mouth = None
            if state in (AvatarState.MUTED, AvatarState.ERROR):
                self._startled_until = -math.inf
            if state is AvatarState.SPEAKING and self._feeling_until > now:
                self._feeling_until = now + FEELING_LASTS_S
            if state in (AvatarState.IDLE, AvatarState.MUTED):
                self._feeling_until = min(self._feeling_until, now + FEELING_AFTER_TALK_S)
            self._state, self._microphone = state, microphone

    def look(self, on: bool) -> None:
        """Show an eye while SAM looks at the screen or the camera is on, and a moment longer."""
        with self._lock:
            if self._looking and not on:
                self._looked_until = self._clock() + LOOK_SHOWN_S
            self._looking = on

    def interrupt(self) -> None:
        """React to being interrupted. Only possible while SAM is speaking."""
        with self._lock:
            self._mouth = None
            if self._state is AvatarState.SPEAKING:
                self._startled_until = self._clock() + STARTLED_S

    def feel(self, expression: Expression) -> None:
        """Show this expression for the current part of the conversation."""
        with self._lock:
            self._feeling = expression
            self._feeling_until = self._clock() + FEELING_LASTS_S

    def speak(self, clip: AudioClip) -> None:
        """Move the mouth to a clip that starts to play now."""
        if not (self.settings.animation and self.settings.lip_sync):
            return
        with self._lock:
            if self._state is not AvatarState.MUTED:
                self._mouth = Mouth(clip, self._clock() + SOUND_DELAY_S)

    def be_quiet(self) -> None:
        with self._lock:
            self._mouth = None

    # What is seen

    @property
    def state(self) -> AvatarState:
        with self._lock:
            return self._shown_state(self._clock())

    @property
    def expression(self) -> Expression:
        with self._lock:
            return self._expression(self._clock())

    def _shown_state(self, now: float) -> AvatarState:
        return AvatarState.INTERRUPTED if now < self._startled_until else self._state

    def _expression(self, now: float) -> Expression:
        feeling = self._feeling if now < self._feeling_until else Expression.NEUTRAL
        return shown(self._shown_state(now), feeling)

    def pose(self) -> dict[str, float]:
        """Move everything a step on and return the pose of this moment."""
        with self._lock:
            now = self._clock()
            passed, self._last = max(0.0, now - self._last), now
            target = self._target(now)
            moving = 0.0
            for control, value in self._values.items():
                goal = target[control]
                if abs(goal - value) <= _STILL or not self.settings.animation:
                    self._values[control] = goal
                    continue
                pace = _PACE.get(control, _FACE_S)
                self._values[control] = value + (goal - value) * (1 - math.exp(-passed / pace))
                # A slow turn of the head needs only half as many pictures.
                wait = _FAST_S if pace < _HEAD_S else 2 * _FAST_S
                moving = min(moving, wait) if moving else wait
            self._moving = moving
            pose = dict(self._values)
            if self.settings.animation:
                self._add_life(pose, now)
            return limited(pose)

    def _target(self, now: float) -> dict[str, float]:
        """Where every control is going. Blinks and breathing come on top of it."""
        state = self._shown_state(now)
        scale = INTENSITY[self.settings.intensity]
        target = dict.fromkeys(CONTROLS, 0.0)
        for control, value in FACES[self._expression(now)].items():
            target[control] = value * scale
        if state in STATE_SIGNS:
            target[STATE_SIGNS[state]] = 1.0
        target["sign_microphone"] = float(self._microphone)
        target["sign_looking"] = float(self._looking or now < self._looked_until)
        if self._mouth is not None and now >= self._mouth.end_s:
            self._mouth = None
        if state is AvatarState.SPEAKING:
            # The sound alone opens the mouth; the feeling shapes its corners.
            opened, wide, round_ = self._mouth.at(now) if self._mouth else CLOSED
            target |= {"mouth_open": opened, "mouth_wide": wide, "mouth_round": round_}
            target["smile"] *= 1 - 0.4 * opened
            target["frown"] *= 1 - 0.6 * opened
        if self.settings.animation:
            if state is AvatarState.THINKING:
                x, y = _THINKING_GAZE
            else:
                attentive = state in (AvatarState.LISTENING, AvatarState.SPEAKING)
                x, y = self._gaze.target(now, attentive=attentive)
            target["gaze_x"] += x
            target["gaze_y"] += y
            target["turn"] += x * 0.5
        return limited(target)

    def _add_life(self, pose: dict[str, float], now: float) -> None:
        closed = self._blinker.closed(now)
        # Eyes that smile are nearly closed already.
        pose["blink"] = max(pose["blink"], closed) * (1 - min(1.0, pose["eye_smile"]))
        pose["eye_smile"] *= 1 - 0.3 * closed
        if self._breathes:
            t = now + self._phase
            pose["breath"] = 0.5 - 0.5 * math.cos(t * 2 * math.pi / 4.2)
            pose["sway"] += 0.6 * math.sin(t * 0.83) + 0.4 * math.sin(t * 1.37)
            pose["tilt"] += 0.12 * math.sin(t * 0.41)

    @property
    def _breathes(self) -> bool:
        return self.settings.animation and self.settings.idle_motion and not self.settings.saver

    def next_picture_in(self) -> float | None:
        """Seconds until the picture has to change, or None if only an event can change it."""
        with self._lock:
            now = self._clock()
            slower = 2 if self.settings.saver else 1
            fast = _FAST_S * slower
            waits = [t - now for t in (self._startled_until, self._feeling_until) if t > now]
            if self.settings.animation:
                blinking = 0 <= now - self._blinker.next_s < BLINK_S + fast
                if blinking or self._mouth is not None:
                    return fast
                if self._moving:
                    return self._moving * slower
                waits += [self._blinker.next_s - now, self._gaze.next_s - now]
                if self._breathes:
                    waits.append(1 / 12)
            return max(0.0, min(waits)) if waits else None
