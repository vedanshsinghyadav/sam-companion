"""Activation state machine tests. No audio, threads, or devices."""

from __future__ import annotations

import itertools

import pytest

from sam.voice.activation import (
    MICROPHONE_STATES,
    TRANSITIONS,
    ActivationController,
    ActivationState,
    InvalidTransitionError,
)
from sam.voice.interfaces import WakeEvent

S = ActivationState
FULL_CYCLE = [
    S.STANDBY,
    S.WAKE_DETECTED,
    S.LISTENING,
    S.PROCESSING,
    S.SPEAKING,
    S.RETURNING,
    S.STANDBY,
]


def _event() -> WakeEvent:
    return WakeEvent("sam", 1.0, "m")


def _at(state: ActivationState) -> ActivationController:
    controller = ActivationController(cooldown_s=0)
    controller._state = state
    return controller


@pytest.mark.parametrize(("start", "target"), list(itertools.product(S, S)))
def test_every_pair_of_states_follows_the_table(
    start: ActivationState, target: ActivationState
) -> None:
    controller = _at(start)
    if target in TRANSITIONS[start]:
        controller.to(target)
        assert controller.state is target
    else:
        with pytest.raises(InvalidTransitionError):
            controller.to(target)
        assert controller.state is start
        assert not controller.try_to(target)


def test_a_full_cycle_reports_every_state() -> None:
    seen: list[ActivationState] = []
    controller = ActivationController(cooldown_s=0, on_change=seen.append)
    for state in FULL_CYCLE:
        controller.to(state)
    assert seen == FULL_CYCLE


def test_changes_made_by_the_listener_are_reported_in_order() -> None:
    seen: list[ActivationState] = []

    def listen(state: ActivationState) -> None:
        if state is S.STANDBY:
            controller.to(S.MUTED)
        seen.append(state)

    controller = ActivationController(cooldown_s=0, on_change=listen)
    controller.to(S.STANDBY)
    assert seen == [S.STANDBY, S.MUTED]


def test_a_change_can_be_announced_later() -> None:
    seen: list[ActivationState] = []
    controller = ActivationController(cooldown_s=0, on_change=seen.append)
    assert controller.try_to(S.STANDBY, announce=False)
    assert seen == []
    controller.announce()
    assert seen == [S.STANDBY]


@pytest.mark.parametrize("state", [s for s in S if s not in (S.DISABLED, S.MUTED)])
def test_mute_and_stop_work_from_every_active_state(state: ActivationState) -> None:
    assert _at(state).try_to(S.MUTED)
    assert _at(state).try_to(S.DISABLED)


def test_mute_can_only_lead_to_standby_or_off() -> None:
    assert TRANSITIONS[S.MUTED] == {S.STANDBY, S.DISABLED}


def test_thinking_speaking_and_muted_never_count_as_microphone_states() -> None:
    assert {S.STANDBY, S.WAKE_DETECTED, S.LISTENING} == MICROPHONE_STATES


@pytest.mark.parametrize("state", [s for s in S if s is not S.STANDBY])
def test_a_wake_phrase_counts_only_in_standby(state: ActivationState) -> None:
    controller = _at(state)
    assert not controller.accept(_event())
    assert controller.state is state
    assert controller.last_event is None


def test_repeated_events_are_accepted_once() -> None:
    controller = _at(S.STANDBY)
    assert [controller.accept(_event()) for _ in range(5)] == [True] + [False] * 4


def test_cooldown_starts_when_standby_returns() -> None:
    now = 100.0
    controller = ActivationController(cooldown_s=2, clock=lambda: now)
    controller.to(S.STANDBY)
    assert controller.accept(_event())  # No cooldown before the first call.
    controller.to(S.RETURNING)
    controller.to(S.STANDBY)
    now = 101.9
    assert not controller.accept(_event())
    now = 102.0
    assert controller.accept(_event())
