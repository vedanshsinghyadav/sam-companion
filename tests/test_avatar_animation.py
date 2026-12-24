"""Expressions, eyes, mouth, and states over time, without a window."""

from __future__ import annotations

import math
import random
from array import array
from itertools import pairwise

import pytest

from sam.avatar.animator import AnimationSettings, Animator
from sam.avatar.expressions import (
    FACES,
    AvatarState,
    Expression,
    expression_for,
    shown,
)
from sam.avatar.eyes import BLINK_EVERY_S, Blinker, Gaze
from sam.avatar.lipsync import CLOSED, Mouth
from sam.avatar.pose import CONTROLS, limited
from sam.companion.adapt import CompanionSettings, Mood
from sam.companion.cues import read_cues
from sam.voice.interfaces import AudioClip

RATE = 24_000


def _random(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - only decides when to blink.


SIGNS = ("sign_listening", "sign_thinking", "sign_muted", "sign_error")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Stage:
    """An animator and a clock that moves on by hand."""

    def __init__(self, seed: int = 1, **settings: object) -> None:
        self.clock = Clock()
        self.animator = Animator(
            AnimationSettings(**settings),  # type: ignore[arg-type]
            clock=self.clock,
            rng=_random(seed),
        )

    def run(self, seconds: float, step: float = 1 / 30) -> list[dict[str, float]]:
        poses = []
        for _ in range(round(seconds / step)):
            self.clock.now += step
            poses.append(self.animator.pose())
        return poses


def tone(hertz: float, seconds: float = 1.0, loud: float = 0.4, rate: int = RATE) -> AudioClip:
    samples = (
        int(32_000 * loud * math.sin(2 * math.pi * hertz * i / rate))
        for i in range(int(seconds * rate))
    )
    return AudioClip(array("h", samples).tobytes(), rate)


# Expressions


def test_all_ten_faces_exist_and_differ() -> None:
    assert set(FACES) == set(Expression) and len(Expression) == 10
    assert len({tuple(sorted(face.items())) for face in FACES.values()}) == 10
    for face in FACES.values():
        assert set(face) <= set(CONTROLS)
        assert all(limited(face)[key] == value for key, value in face.items())


def test_the_state_wins_only_where_it_matters_more() -> None:
    sad = Expression.SAD
    assert shown(AvatarState.SPEAKING, sad) is sad
    assert shown(AvatarState.MUTED, sad) is Expression.NEUTRAL
    assert shown(AvatarState.ERROR, sad) is Expression.CONFUSED
    assert shown(AvatarState.THINKING, Expression.NEUTRAL) is Expression.THINKING


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I'm so happy today!", Expression.EXCITED),
        ("main bahut udaas hoon", Expression.SAD),
        ("I'm really worried about my exam", Expression.CALM),
        ("My friend is sad", Expression.NEUTRAL),
        ("What is the capital of France?", Expression.NEUTRAL),
        ("I'm happy but also scared", Expression.CALM),
        ("I want to kill myself", Expression.CONCERNED),
    ],
)
def test_the_mood_of_v7_chooses_the_face(text: str, expected: Expression) -> None:
    mood = Mood()
    mood.hear(read_cues(text))
    assert expression_for(mood, CompanionSettings()) is expected


def test_the_face_respects_the_v7_switch_and_weak_signs() -> None:
    mood = Mood()
    mood.hear(read_cues("I am so sad"))
    assert expression_for(mood, CompanionSettings(notice_feelings=False)) is Expression.NEUTRAL
    mood.hear(read_cues("It still doesn't work"))
    assert expression_for(mood, CompanionSettings()) is Expression.CALM, "still gentle"
    mood.clear()
    mood.hear(read_cues("It still doesn't work"))
    guess = mood.reading.cues[0].confidence if mood.reading.cues else 0
    expected = Expression.NEUTRAL if guess < 2 else Expression.CONCERNED
    assert expression_for(mood, CompanionSettings()) is expected


def test_faces_change_smoothly_and_arrive() -> None:
    stage = Stage(idle_motion=False)
    stage.run(1)
    stage.animator.feel(Expression.HAPPY)
    smiles = [pose["smile"] for pose in stage.run(1.5)]
    assert all(b >= a for a, b in pairwise(smiles))
    assert max(b - a for a, b in pairwise(smiles)) < 0.25, "no jump"
    assert smiles[-1] == pytest.approx(0.9, abs=0.01)


@pytest.mark.parametrize(("intensity", "smile"), [("subtle", 0.54), ("expressive", 1.0)])
def test_intensity(intensity: str, smile: float) -> None:
    stage = Stage(intensity=intensity)
    stage.animator.feel(Expression.HAPPY)
    assert stage.run(2)[-1]["smile"] == pytest.approx(smile, abs=0.02)


def test_a_feeling_fades_after_the_talk() -> None:
    stage = Stage()
    stage.animator.feel(Expression.SAD)
    stage.animator.set_state(AvatarState.SPEAKING)
    stage.run(20, 0.1)
    assert stage.animator.expression is Expression.SAD
    stage.animator.set_state(AvatarState.IDLE)
    stage.run(9, 0.1)
    assert stage.animator.expression is Expression.NEUTRAL


# Eyes


def test_blinks_are_complete_and_irregular() -> None:
    blinker, starts, now, closed = Blinker(_random(3), 0.0), [], 0.0, 0.0
    while now < 600:
        now += 0.02
        value = blinker.closed(now)
        assert 0 <= value <= 1
        if value and not closed:
            starts.append(now)
        closed = value
    gaps = [b - a for a, b in pairwise(starts)]
    single = [gap for gap in gaps if gap > 1]
    assert min(single) >= BLINK_EVERY_S[0] and max(single) <= BLINK_EVERY_S[1] + 0.5
    assert 80 < len(starts) < 260
    assert len({round(gap, 1) for gap in single}) > 15, "not like a machine"
    assert len(gaps) > len(single), "sometimes twice"


def test_a_late_picture_does_not_leave_the_eyes_closed() -> None:
    blinker = Blinker(_random(3), 0.0)
    assert blinker.closed(500.0) == 0.0


def test_the_gaze_returns_to_the_user_and_stays_there_while_listening() -> None:
    gaze, now, seen = Gaze(_random(5), 0.0), 0.0, []
    for _ in range(3_000):
        now += 0.1
        seen.append(gaze.target(now, attentive=False))
    assert 0.3 < seen.count((0.0, 0.0)) / len(seen) < 0.7
    assert all(abs(x) <= 0.6 and abs(y) <= 0.3 for x, y in seen)
    for _ in range(1_000):
        now += 0.1
        x, y = gaze.target(now, attentive=True)
        assert abs(x) <= 0.12 and abs(y) <= 0.06


def test_without_animation_nothing_moves_by_itself() -> None:
    stage = Stage(animation=False)
    assert stage.animator.next_picture_in() is None
    first = stage.run(0.1)[0]
    assert all(pose == first for pose in stage.run(20, 0.1))
    stage.animator.feel(Expression.HAPPY)
    assert stage.run(0.04)[0]["smile"] == 0.9, "the face still changes, at once"
    assert stage.animator.next_picture_in() == pytest.approx(90, abs=1)


# Mouth


def test_the_mouth_follows_the_sound() -> None:
    loud, quiet = tone(200, 0.5), AudioClip(bytes(RATE), RATE)
    mouth = Mouth(AudioClip(loud.pcm + quiet.pcm + loud.pcm, RATE), 10.0)
    assert mouth.at(9.9) == CLOSED
    assert mouth.at(10.25)[0] > 0.4
    assert mouth.at(10.75) == CLOSED, "a pause closes it"
    assert mouth.at(11.25)[0] > 0.4
    assert mouth.at(11.6) == CLOSED


def test_dark_sounds_are_round_and_bright_ones_wide() -> None:
    dark, bright, hiss = (Mouth(tone(hz), 0.0).at(0.5) for hz in (250, 1_800, 6_000))
    assert dark[2] > 0.3 and dark[1] == 0
    assert bright[1] > 0.3 and bright[2] == 0
    assert hiss[0] < bright[0], "an 's' hardly opens the mouth"


@pytest.mark.parametrize("rate", [16_000, 22_050, 48_000])
def test_other_sample_rates_and_volumes_look_the_same(rate: int) -> None:
    expected = Mouth(tone(250), 0.0).at(0.5)
    for loud in (0.02, 0.9):
        assert Mouth(tone(250, loud=loud, rate=rate), 0.0).at(0.5) == pytest.approx(
            expected, abs=0.15
        )


@pytest.mark.parametrize("pcm", [b"", b"\x01\x00", bytes(400), b"\x01\x00" * 5_000])
def test_strange_sound_keeps_the_mouth_closed(pcm: bytes) -> None:
    mouth = Mouth(AudioClip(pcm, RATE), 0.0)
    assert {mouth.at(t / 100) for t in range(30)} == {CLOSED}


def test_speaking_moves_the_mouth_and_an_end_closes_it() -> None:
    stage = Stage(idle_motion=False)
    stage.animator.set_state(AvatarState.SPEAKING)
    stage.animator.speak(tone(300, 1.0))
    assert max(pose["mouth_open"] for pose in stage.run(0.8)) > 0.4
    assert stage.run(1.0)[-1]["mouth_open"] == 0


@pytest.mark.parametrize("settings", [{"lip_sync": False}, {"animation": False}])
def test_lip_sync_can_be_turned_off(settings: dict[str, bool]) -> None:
    stage = Stage(**settings)
    stage.animator.set_state(AvatarState.SPEAKING)
    stage.animator.speak(tone(300))
    assert max(pose["mouth_open"] for pose in stage.run(0.8)) == 0


# States


def test_each_state_shows_only_its_own_sign() -> None:
    stage = Stage()
    signs = dict.fromkeys(AvatarState) | {
        AvatarState.LISTENING: "sign_listening", AvatarState.THINKING: "sign_thinking",
        AvatarState.MUTED: "sign_muted", AvatarState.ERROR: "sign_error",
    }  # fmt: skip
    for state, sign in signs.items():
        if state is AvatarState.INTERRUPTED:
            continue
        stage.animator.set_state(state)
        pose = stage.run(1.5)[-1]
        assert {name for name in SIGNS if pose[name] > 0} == ({sign} if sign else set())


def test_an_interruption_is_only_a_reaction_to_speaking() -> None:
    stage = Stage()
    stage.animator.interrupt()
    assert stage.animator.state is AvatarState.IDLE
    with pytest.raises(ValueError, match="interrupt"):
        stage.animator.set_state(AvatarState.INTERRUPTED)
    stage.animator.set_state(AvatarState.SPEAKING)
    stage.animator.speak(tone(300, 5))
    stage.run(0.5)
    stage.animator.interrupt()
    stage.animator.set_state(AvatarState.LISTENING)
    assert stage.animator.state is AvatarState.INTERRUPTED
    assert stage.animator.expression is Expression.SURPRISED
    stage.run(0.8)
    assert stage.animator.state is AvatarState.LISTENING


def test_mute_wins_at_once_and_silences_the_mouth() -> None:
    stage = Stage()
    stage.animator.set_state(AvatarState.SPEAKING, microphone=True)
    stage.animator.speak(tone(300, 5))
    assert stage.run(1)[-1]["sign_microphone"] == 1
    stage.animator.interrupt()
    stage.animator.set_state(AvatarState.MUTED)
    assert stage.animator.state is AvatarState.MUTED
    stage.animator.speak(tone(300, 5))  # A piece that was already on its way.
    pose = stage.run(1)[-1]
    assert (pose["mouth_open"], pose["sign_microphone"], pose["sign_muted"]) == (0, 0, 1)


def test_every_order_of_events_gives_a_valid_face() -> None:
    rng = _random(11)
    stage = Stage(intensity="expressive")
    states = [state for state in AvatarState if state is not AvatarState.INTERRUPTED]
    for _ in range(400):
        rng.choice([
            lambda: stage.animator.set_state(rng.choice(states), microphone=rng.random() < 0.5),
            lambda: stage.animator.feel(rng.choice(list(Expression))),
            lambda: stage.animator.speak(tone(300, 0.05)),
            stage.animator.interrupt,
            stage.animator.be_quiet,
        ])()  # fmt: skip
        for pose in stage.run(0.2, rng.choice([0.01, 0.1])):
            assert pose == limited(pose) and set(pose) == set(CONTROLS)


# Resources


def test_pictures_are_drawn_only_as_often_as_needed() -> None:
    def rate(stage: Stage, seconds: float = 60) -> float:
        end, count = stage.clock.now + seconds, 0
        while stage.clock.now < end:
            stage.animator.pose()
            count += 1
            stage.clock.now += max(0.01, stage.animator.next_picture_in() or seconds)
        return count / seconds

    assert rate(Stage()) < 16
    assert rate(Stage(idle_motion=False)) < 9
    assert rate(Stage(saver=True)) < 6
    speaking = Stage()
    speaking.animator.set_state(AvatarState.SPEAKING)
    speaking.animator.speak(tone(300, 61))
    assert 25 < rate(speaking) <= 31
