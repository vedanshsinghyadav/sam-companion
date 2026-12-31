"""The settings a person can change without writing code, in plain words.

The window draws its controls from this list, so a setting is described only once. What is
allowed is decided by `validate_config`; the limits here are the same or narrower.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class Kind(Enum):
    SWITCH = "switch"
    CHOICE = "choice"
    NUMBER = "number"
    MICROPHONE = "microphone"
    SPEAKER = "speaker"
    VOICE = "voice"
    HEARING = "hearing"
    MODE = "mode"


@dataclass(frozen=True, slots=True)
class Setting:
    path: str
    page: str
    group: str
    label: str
    help: str
    kind: Kind
    choices: tuple[tuple[Any, str], ...] = ()
    low: float = 0.0
    high: float = 1.0
    step: float = 1.0
    unit: str = ""
    shown_times: float = 1.0  # 100 shows 0.8 as 80.

    def problem(self, value: Any) -> str | None:
        """Say in plain words why this value cannot be used, or None."""
        if self.kind is Kind.SWITCH and not isinstance(value, bool):
            return f"{self.label} can only be on or off."
        if self.kind is Kind.CHOICE and value not in [key for key, _ in self.choices]:
            return f"{self.label} must be one of: {', '.join(t for _, t in self.choices)}."
        if self.kind is Kind.NUMBER and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not self.low <= value <= self.high
        ):
            low, high = (f"{limit * self.shown_times:g}" for limit in (self.low, self.high))
            return f"{self.label} must be between {low} and {high}{self.unit}."
        return None


def _switch(path: str, page: str, group: str, label: str, text: str) -> Setting:
    return Setting(path, page, group, label, text, Kind.SWITCH)


def _choice(
    path: str, page: str, group: str, label: str, text: str, *choices: tuple[Any, str]
) -> Setting:
    return Setting(path, page, group, label, text, Kind.CHOICE, choices)


_INTENSITY = (("subtle", "Subtle"), ("balanced", "Balanced"), ("expressive", "Expressive"))

CATALOG: tuple[Setting, ...] = (
    # Personality
    Setting("modes.personality_mode", "personality", "How SAM is with you", "Mode",
            "Changes how SAM talks. Who she is, and her safety rules, stay the same.", Kind.MODE),
    _choice("personality.warmth", "personality", "Style", "Warmth",
            "How affectionate SAM sounds.",
            ("reserved", "Reserved"), ("balanced", "Balanced"), ("warm", "Warm")),
    _choice("personality.playfulness", "personality", "Style", "Playfulness",
            "How much SAM jokes and teases.",
            ("off", "Off"), ("light", "Light"), ("moderate", "Playful")),
    _choice("personality.response_length", "personality", "Style", "Length of answers",
            "Adaptive follows your question.",
            ("concise", "Short"), ("adaptive", "Adaptive"), ("expressive", "Detailed")),
    _choice("personality.language_mix", "personality", "Style", "Language",
            "Same as you: SAM answers in the language you use.",
            ("mirror", "Same as you"), ("hinglish", "Hinglish"), ("hindi", "Hindi"),
            ("english", "English")),
    _choice("companion.address", "personality", "Style", "How Hindi addresses you",
            "Hindi verbs change with this. SAM never guesses it.",
            ("neutral", "Neutral"), ("masculine", "Masculine"), ("feminine", "Feminine")),
    _switch("companion.notice_feelings", "personality", "Feelings", "Notice how I feel",
            "Guesses a mood from your words only. It is never saved or logged."),
    _switch("companion.adapt_answers", "personality", "Feelings", "Adapt answers to my mood",
            "For example calmer words when you sound stressed."),
    _switch("companion.adapt_voice", "personality", "Feelings", "Adapt the voice to my mood",
            "Speaks a little slower or livelier."),
    _choice("companion.intensity", "personality", "Feelings", "How strongly SAM reacts",
            "The size of all these changes.", *_INTENSITY),

    # Voice
    Setting("voice.tts.voice", "voice", "SAM's voice", "Voice",
            "The Hindi voices also speak English and Hinglish.", Kind.VOICE),
    Setting("voice.tts.speed", "voice", "SAM's voice", "Speed",
            "How fast SAM speaks.", Kind.NUMBER, low=0.5, high=2.0, step=0.05, unit=" %",
            shown_times=100),
    Setting("voice.tts.volume", "voice", "SAM's voice", "Volume",
            "Only SAM's own voice, not the volume of Windows.", Kind.NUMBER, low=0.0, high=1.0,
            step=0.05, unit=" %", shown_times=100),
    _switch("voice.wake.speak_reply", "voice", "SAM's voice", "Speak the answers",
            "Off: answers to your voice are only shown as text."),
    Setting("voice.output_device", "voice", "Devices", "Speaker", "Where SAM's voice comes out.",
            Kind.SPEAKER),
    Setting("voice.input_device", "voice", "Devices", "Microphone",
            "Which microphone SAM uses after you turn listening on.", Kind.MICROPHONE),
    Setting("voice.stt.model", "voice", "Understanding you", "Speech recognition",
            "Hinglish writes mixed Hindi and English best. Smaller ones need less memory.",
            Kind.HEARING),
    _switch("voice.wake.enabled", "voice", "Wake word", "Allow the wake word",
            "Lets SAM wait for her name after you press Start listening. While she waits, the "
            "microphone is on, and the sound stays on this computer."),
    _choice("conversation.barge_in", "voice", "Wake word", "Interrupt SAM while she speaks",
            "Your voice needs headphones, or SAM may interrupt herself.",
            ("off", "No"), ("wake_word", "With her name"), ("speech", "With my voice")),
    Setting("conversation.follow_up_seconds", "voice", "Wake word", "Keep listening afterwards",
            "How long you can go on talking without saying her name. 0 turns it off.",
            Kind.NUMBER, low=0, high=30, unit=" s"),
    Setting("voice.wake.end_silence_seconds", "voice", "Wake word", "Pause that ends a sentence",
            "Longer if SAM cuts you off, shorter for faster answers.", Kind.NUMBER, low=0.5,
            high=5, step=0.1, unit=" s"),

    # Avatar
    _switch("avatar.enabled", "avatar", "Figure", "Show the avatar",
            "A small drawn figure on the desktop that shows what SAM does."),
    Setting("avatar.size", "avatar", "Figure", "Size", "Height of the figure.", Kind.NUMBER,
            low=120, high=1000, step=10, unit=" px"),
    _switch("avatar.always_on_top", "avatar", "Figure", "Always on top",
            "Stays in front of other windows."),
    _switch("avatar.click_through", "avatar", "Figure", "Clicks go through",
            "The mouse reaches what is behind. The figure then cannot be dragged."),
    _switch("avatar.animation", "avatar", "Movement", "Animation",
            "Off: the figure only changes its face."),
    _switch("avatar.idle_motion", "avatar", "Movement", "Small movements while waiting",
            "Breathing and blinking."),
    _switch("avatar.lip_sync", "avatar", "Movement", "Move the mouth while speaking",
            "Follows the sound of SAM's voice."),
    _choice("avatar.intensity", "avatar", "Movement", "Strength of expressions and movement",
            "From nearly still to lively.", *_INTENSITY),
    _choice("avatar.performance", "avatar", "Movement", "Smoothness",
            "Saver draws fewer pictures per second.",
            ("auto", "Automatic"), ("smooth", "Smooth"), ("saver", "Saver")),

    # AI models
    Setting("conversation.keep_loaded_minutes", "models", "Behavior", "Keep the AI model loaded",
            "After the last answer. Longer answers faster, shorter frees memory earlier.",
            Kind.NUMBER, low=0, high=120, unit=" min"),
    Setting("conversation.max_reply_tokens", "models", "Behavior", "Longest answer",
            "In pieces of words. 320 is roughly 200 English words.", Kind.NUMBER, low=64,
            high=1024, step=32),
    Setting("conversation.temperature", "models", "Behavior", "Variety",
            "Low is steady and factual, high is more surprising.", Kind.NUMBER, low=0, high=1.5,
            step=0.1),
    _choice("conversation.context_tokens", "models", "Behavior", "Remembered conversation",
            "How much of the current talk the model can see. More needs more memory.",
            (2048, "Short"), (4096, "Normal"), (8192, "Long")),
    _choice("modes.resource_mode", "models", "Computer", "Resource use",
            "Low resource frees models early. Gaming stops the AI model and the avatar.",
            ("normal", "Normal"), ("eco", "Eco"), ("low_resource", "Low resource"),
            ("gaming_focus", "Gaming")),
    _switch("desktop.free_memory_when_low", "models", "Computer", "Free memory when it gets low",
            "Drops SAM's own unused models. Other programs are never touched."),

    # Memory
    _switch("memory.incognito", "memory", "Privacy", "Incognito",
            "SAM neither reads nor writes her memory."),
    _switch("conversation.use_memory", "memory", "Privacy", "Use my notes in conversations",
            "Off: the notes stay, but SAM does not look at them."),

    # This program
    _choice("desktop.theme", "system", "Window", "Colors", "Automatic follows Windows.",
            ("auto", "Automatic"), ("light", "Light"), ("dark", "Dark")),
    _switch("desktop.close_to_tray", "system", "Window", "Keep running when closed",
            "Closing the window leaves SAM as a small icon next to the clock."),
    _switch("desktop.listen_on_start", "system", "Window", "Listen as soon as SAM opens",
            "Turns the microphone on by itself, to wait for her name. A sign always shows it."),
)  # fmt: skip

BY_PATH = {setting.path: setting for setting in CATALOG}


def on_page(page: str) -> dict[str, list[Setting]]:
    """The settings of one page, by group, in order."""
    groups: dict[str, list[Setting]] = {}
    for setting in CATALOG:
        if setting.page == page:
            groups.setdefault(setting.group, []).append(setting)
    return groups
