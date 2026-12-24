"""Turn cues into short advice for the language model and a gentle change of voice."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sam.companion.cues import NOTHING, Confidence, Feeling, Reading

KEEPS_FOR = 3  # Messages for which a heavy mood still softens SAM's tone.
CAREFUL_FOR = 6  # Messages after which a helpline is named again if the danger goes on.
_HEAVY = frozenset({Feeling.SADNESS, Feeling.WORRY})


@dataclass(frozen=True, slots=True)
class CompanionSettings:
    """The user's choices. Turning `notice_feelings` off switches all of this off."""

    notice_feelings: bool = True
    adapt_answers: bool = True
    adapt_voice: bool = True
    intensity: str = "balanced"  # `subtle`, `balanced`, or `expressive`.
    address: str = "neutral"  # `neutral`, `masculine`, or `feminine` forms in Hindi.
    custom_mode: str | None = None  # One of `custom_modes`; None means a built-in mode.
    custom_modes: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Delivery:
    """How an answer is spoken: `pace` 1.0 is normal, `pause_s` follows each sentence."""

    pace: float = 1.0
    pause_s: float = 0.0


@dataclass(slots=True)
class Mood:
    """The feeling of the conversation right now. Lives and dies with the session."""

    reading: Reading = NOTHING  # Of the newest message.
    lasting: Feeling | None = None  # A heavy feeling from a few messages ago.
    left: int = 0
    help_told: int = 0  # Messages for which SAM remembers that she named a helpline.

    def hear(self, reading: Reading) -> None:
        self.reading = reading
        self.help_told = max(0, self.help_told - 1)
        heavy = next(
            (
                cue.feeling
                for cue in reading.cues
                if cue.feeling in _HEAVY and cue.confidence >= Confidence.LIKELY
            ),
            None,
        )
        if heavy is not None:
            self.lasting, self.left = heavy, KEEPS_FOR
        elif any(c.feeling is Feeling.JOY and c.confidence >= 2 for c in reading.cues):
            self.lasting, self.left = None, 0
        else:
            self.left = max(0, self.left - 1)
            self.lasting = self.lasting if self.left else None

    @property
    def in_danger(self) -> bool:
        """True if the user spoke of hurting themselves now or a few messages ago."""
        return self.reading.crisis or self.help_told > 0

    def clear(self) -> None:
        self.reading, self.lasting, self.left, self.help_told = NOTHING, None, 0, 0


# Rules only catch clear wording. The model reads the rest, so it gets the same advice in short.
GENERAL_ADVICE = {
    "subtle": "Let your tone fit how a message sounds, but do not comment on feelings.",
    "balanced": (
        "Let your answer fit how a message sounds. Sad: be gentle and listen, no quick advice. "
        "Annoyed: one useful step. Worried: calm, one small step. Confused: explain more simply. "
        "Tired: keep it short. Happy: be glad with them. Neutral: just answer. It is only your "
        "guess, so do not announce it."
    ),
}


def general_advice(settings: CompanionSettings) -> str:
    """Return the lasting part of the advice, or an empty text if it is turned off."""
    if not (settings.notice_feelings and settings.adapt_answers):
        return ""
    return GENERAL_ADVICE["subtle" if settings.intensity == "subtle" else "balanced"]


# For each feeling: what to do when the user only shares it, and when they ask for something.
_ADVICE = {
    Feeling.JOY: (
        "Share the joy in a few lively words.",
        "Share the joy in a few words, then answer.",
    ),
    Feeling.SADNESS: (
        "Answer gently in one or two sentences, like a close friend, and leave them room to "
        "talk. No advice, no jokes, no cheering up.",
        "Begin with one short caring phrase, then give the help they asked for.",
    ),
    Feeling.FRUSTRATION: (
        "Take it seriously in a few words, then offer one concrete next step.",
        "Show in a few words that you see the annoyance, then give the most useful step first.",
    ),
    Feeling.WORRY: (
        "Stay calm and name one small thing that helps now. Do not promise that all will be "
        "well.",
        "Stay calm and give one or two small concrete steps. Do not promise that all will be "
        "well.",
    ),
    Feeling.CONFUSION: (
        "Explain it in simpler words with one small everyday example, and keep it short.",
        "Explain it in simpler words with one small everyday example, and keep it short.",
    ),
    Feeling.UNCERTAINTY: (
        "Help them weigh it: name what matters most, and leave the decision to them.",
        "Help them weigh it: say honestly what you would lean to and why, and leave the "
        "decision to them.",
    ),
    Feeling.TIREDNESS: (
        "Answer in one or two easy sentences.",
        "Keep the answer short and easy.",
    ),
}
_MOOD_WORD = {
    Feeling.JOY: "happy",
    Feeling.SADNESS: "sad",
    Feeling.FRUSTRATION: "frustrated",
    Feeling.WORRY: "worried",
    Feeling.CONFUSION: "confused",
    Feeling.UNCERTAINTY: "unsure what to decide",
    Feeling.TIREDNESS: "tired",
}
_CRISIS = (
    "The user may be in danger of hurting themselves. Stay calm, kind, and serious. Listen, do "
    "not judge, do not joke, and never describe any method. Encourage them to talk to somebody "
    "they trust now, or to call Tele-MANAS on 14416 in India or 112 in an emergency."
)


def advice(mood: Mood, settings: CompanionSettings) -> str:
    """Return a note for the newest message, or an empty text if nothing should change."""
    reading = mood.reading
    if mood.in_danger:
        return _CRISIS
    if not (settings.notice_feelings and settings.adapt_answers):
        return ""
    subtle = settings.intensity == "subtle"
    cues = [c for c in reading.cues if c.confidence > Confidence.HINT or not subtle]
    if not cues:
        if mood.lasting is None:
            return ""
        return (
            f"A moment ago the user seemed {_MOOD_WORD[mood.lasting]}. Keep a gentle tone, but "
            "just answer; do not bring it up again."
        )
    feelings = " and ".join(_MOOD_WORD[cue.feeling] for cue in cues)
    if cues[0].confidence is Confidence.STATED:
        parts = [f"The user says they feel {feelings}."]
    else:
        parts = [f"The user may be {feelings}. That is only a guess, so do not state it."]
    if len(cues) == 2 and reading.mixed:
        parts.append("Take both feelings seriously in one or two sentences.")
    else:
        parts.append(_ADVICE[cues[0].feeling][reading.wants_help])
    if subtle:
        parts.append("Let it show only in your tone; do not comment on feelings.")
    elif settings.intensity == "expressive":
        parts.append("You may show your warmth openly.")
    if cues[0].feeling is not Feeling.JOY:
        parts.append(
            "Do not pity, and do not use pet names. Start naturally, never with 'I understand' "
            "or 'It sounds like'."
        )
    return " ".join(parts)


_DELIVERY = {
    Feeling.JOY: Delivery(1.05),
    Feeling.SADNESS: Delivery(0.92, 0.2),
    Feeling.WORRY: Delivery(0.94, 0.15),
    Feeling.CONFUSION: Delivery(0.92, 0.2),
    Feeling.TIREDNESS: Delivery(0.95, 0.1),
}


def delivery(mood: Mood, settings: CompanionSettings) -> Delivery:
    """Choose a slightly different pace. A guess that is only a hint changes nothing."""
    if mood.in_danger:
        return _DELIVERY[Feeling.SADNESS]
    if not (settings.notice_feelings and settings.adapt_voice):
        return Delivery()
    strong = [c.feeling for c in mood.reading.cues if c.confidence > Confidence.HINT]
    if mood.reading.mixed:
        return Delivery()
    feeling = strong[0] if strong else mood.lasting
    chosen = _DELIVERY.get(feeling, Delivery()) if feeling else Delivery()
    if settings.intensity == "subtle":
        return Delivery(1 + (chosen.pace - 1) / 2, chosen.pause_s / 2)
    return chosen
