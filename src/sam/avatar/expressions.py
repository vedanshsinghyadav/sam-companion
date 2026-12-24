"""What the face shows: ten expressions, seven states, and which one wins."""

from __future__ import annotations

from enum import Enum

from sam.companion.adapt import CompanionSettings, Mood
from sam.companion.cues import Confidence, Feeling


class AvatarState(Enum):
    """What SAM is doing. The figure shows it, and never decides it."""

    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"  # Shown for a moment after the user spoke over SAM.
    MUTED = "muted"
    ERROR = "error"


class Expression(Enum):
    NEUTRAL = "neutral"
    HAPPY = "happy"
    SMILING = "smiling"
    SAD = "sad"
    THINKING = "thinking"
    CONFUSED = "confused"
    SURPRISED = "surprised"
    CONCERNED = "concerned"
    EXCITED = "excited"
    CALM = "calm"


FACES: dict[Expression, dict[str, float]] = {
    Expression.NEUTRAL: {"smile": 0.25},
    Expression.HAPPY: {"smile": 0.9, "eye_smile": 0.35, "brow_up": 0.3, "blush": 0.5},
    Expression.SMILING: {"smile": 0.65, "brow_up": 0.15, "blush": 0.2},
    Expression.SAD: {"frown": 0.8, "brow_sad": 0.9, "blink": 0.22, "gaze_y": 0.25, "nod": 0.4},
    Expression.THINKING: {"mouth_round": 0.35, "brow_up": 0.45, "tilt": 0.35},
    Expression.CONFUSED: {"frown": 0.35, "brow_sad": 0.45, "brow_up": 0.3, "tilt": -0.7},
    Expression.SURPRISED: {"eye_wide": 1.0, "brow_up": 1.0, "mouth_round": 0.8,
                           "mouth_open": 0.35},
    Expression.CONCERNED: {"frown": 0.25, "brow_sad": 0.75, "tilt": 0.3, "nod": 0.2},
    Expression.EXCITED: {"smile": 1.0, "mouth_open": 0.4, "eye_smile": 0.2, "eye_wide": 0.25,
                         "brow_up": 0.8, "blush": 0.8},
    Expression.CALM: {"smile": 0.45, "blink": 0.12, "brow_sad": 0.1, "nod": 0.1},
}  # fmt: skip

# What a state looks like by itself, and the signs that belong to it.
STATE_FACES = {
    AvatarState.IDLE: Expression.NEUTRAL,
    AvatarState.LISTENING: Expression.SMILING,
    AvatarState.THINKING: Expression.THINKING,
    AvatarState.SPEAKING: Expression.SMILING,
    AvatarState.INTERRUPTED: Expression.SURPRISED,
    AvatarState.MUTED: Expression.NEUTRAL,
    AvatarState.ERROR: Expression.CONFUSED,
}
STATE_SIGNS = {
    AvatarState.LISTENING: "sign_listening",
    AvatarState.THINKING: "sign_thinking",
    AvatarState.MUTED: "sign_muted",
    AvatarState.ERROR: "sign_error",
}
# In these states the state itself matters more than a feeling.
_STATE_WINS = {AvatarState.INTERRUPTED, AvatarState.MUTED, AvatarState.ERROR}

INTENSITY = {"subtle": 0.6, "balanced": 1.0, "expressive": 1.25}


def shown(state: AvatarState, feeling: Expression) -> Expression:
    """Decide between the face of the state and that of the conversation."""
    if state in _STATE_WINS or feeling is Expression.NEUTRAL:
        return STATE_FACES[state]
    return feeling


# SAM's own face, not a copy of the user's: she is calm with somebody who worries.
_STATED = {
    Feeling.JOY: Expression.EXCITED,
    Feeling.SADNESS: Expression.SAD,
    Feeling.FRUSTRATION: Expression.CONCERNED,
    Feeling.WORRY: Expression.CALM,
    Feeling.CONFUSION: Expression.CALM,
    Feeling.UNCERTAINTY: Expression.THINKING,
    Feeling.TIREDNESS: Expression.CALM,
}
_LIKELY = _STATED | {
    Feeling.JOY: Expression.HAPPY,
    Feeling.SADNESS: Expression.CONCERNED,
}


def expression_for(mood: Mood, settings: CompanionSettings) -> Expression:
    """Choose SAM's face for the mood of the conversation. Weak signs change nothing."""
    if mood.in_danger:
        return Expression.CONCERNED
    if not settings.notice_feelings:
        return Expression.NEUTRAL
    cues = [cue for cue in mood.reading.cues if cue.confidence > Confidence.HINT]
    if len(cues) > 1 and mood.reading.mixed:
        return Expression.CALM
    if cues:
        stated = cues[0].confidence is Confidence.STATED
        return (_STATED if stated else _LIKELY)[cues[0].feeling]
    return Expression.NEUTRAL if mood.lasting is None else Expression.CALM
