"""Activation state machine for wake-word use. No audio, threads, or devices in here."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from enum import Enum

from sam.voice.errors import VoiceError
from sam.voice.interfaces import WakeEvent


class ActivationState(Enum):
    DISABLED = "disabled"
    STANDBY = "standby"
    WAKE_DETECTED = "wake_detected"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    INTERRUPTIBLE = "speaking_interruptible"  # Speaking with the microphone open.
    RETURNING = "returning_to_standby"
    MUTED = "muted"
    ERROR = "error"


_S = ActivationState
_ALWAYS = {_S.MUTED, _S.DISABLED, _S.ERROR}
TRANSITIONS: dict[ActivationState, frozenset[ActivationState]] = {
    _S.DISABLED: frozenset({_S.STANDBY, _S.MUTED}),
    _S.STANDBY: frozenset(_ALWAYS | {_S.WAKE_DETECTED}),
    _S.WAKE_DETECTED: frozenset(_ALWAYS | {_S.LISTENING, _S.RETURNING}),
    _S.LISTENING: frozenset(_ALWAYS | {_S.PROCESSING, _S.RETURNING}),
    _S.PROCESSING: frozenset(
        _ALWAYS | {_S.SPEAKING, _S.INTERRUPTIBLE, _S.LISTENING, _S.RETURNING}
    ),
    _S.SPEAKING: frozenset(_ALWAYS | {_S.LISTENING, _S.RETURNING}),
    _S.INTERRUPTIBLE: frozenset(_ALWAYS | {_S.LISTENING, _S.RETURNING}),
    _S.RETURNING: frozenset(_ALWAYS | {_S.STANDBY}),
    _S.MUTED: frozenset({_S.STANDBY, _S.DISABLED}),
    _S.ERROR: frozenset({_S.STANDBY, _S.MUTED, _S.DISABLED}),
}
# The microphone may be open only in these states.
MICROPHONE_STATES = frozenset(
    {_S.STANDBY, _S.WAKE_DETECTED, _S.LISTENING, _S.INTERRUPTIBLE}
)


class InvalidTransitionError(VoiceError):
    """The requested activation state cannot follow the current one."""


class ActivationController:
    """Decides which state may follow which, and whether a wake event counts."""

    def __init__(
        self,
        *,
        cooldown_s: float,
        on_change: Callable[[ActivationState], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cooldown_s = cooldown_s
        self._on_change = on_change
        self._clock = clock
        self._lock = threading.RLock()
        self._state = ActivationState.DISABLED
        self._quiet_until = 0.0
        self._unannounced: deque[ActivationState] = deque()
        self._announcing = threading.Lock()
        self.last_event: WakeEvent | None = None

    @property
    def state(self) -> ActivationState:
        return self._state

    def to(self, target: ActivationState, *, announce: bool = True) -> None:
        """Move to `target`, or raise InvalidTransitionError and change nothing.

        A caller that holds a lock passes `announce=False` and calls `announce()` later.
        """
        with self._lock:
            self._set(target)
        if announce:
            self.announce()

    def _set(self, target: ActivationState) -> None:
        if target not in TRANSITIONS[self._state]:
            raise InvalidTransitionError(
                f"Voice cannot go from {self._state.value} to {target.value}."
            )
        self._state = target
        self._unannounced.append(target)
        if target is ActivationState.STANDBY and self.last_event is not None:
            self._quiet_until = self._clock() + self._cooldown_s

    def announce(self) -> None:
        """Tell the listener about new states, in order. A slow listener blocks nobody."""
        while self._unannounced:
            if not self._announcing.acquire(blocking=False):
                return  # Another thread is announcing and will take these too.
            try:
                while self._unannounced:
                    state = self._unannounced.popleft()
                    if self._on_change is not None:
                        self._on_change(state)
            finally:
                self._announcing.release()

    def try_to(self, target: ActivationState, *, announce: bool = True) -> bool:
        """Like `to`, but returns False when mute, stop, or an error got there first."""
        try:
            self.to(target, announce=announce)
        except InvalidTransitionError:
            return False
        return True

    def accept(self, event: WakeEvent) -> bool:
        """Accept an event only in standby and outside the cooldown."""
        with self._lock:
            if self._state is not ActivationState.STANDBY or self._clock() < self._quiet_until:
                return False
            self.last_event = event
            self._set(ActivationState.WAKE_DETECTED)
        self.announce()
        return True
