"""Companion modes: how SAM talks. Who she is never depends on a mode."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_MANNER_CHARS = 300
MAX_CUSTOM_MODES = 20
MODE_STYLES = {
    "warmth": ("reserved", "balanced", "warm"),
    "playfulness": ("off", "light", "moderate"),
    "response_length": ("concise", "adaptive", "expressive"),
}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}\Z")


@dataclass(frozen=True, slots=True)
class Mode:
    name: str
    manner: str  # Added to the constitution's own line for a built-in mode.
    style: Mapping[str, str] = field(default_factory=dict)
    custom: bool = False

    @property
    def title(self) -> str:
        return self.name.replace("_", " ")


# The constitution describes each mode. These lines make the difference audible.
BUILT_IN = {
    mode.name: mode
    for mode in (
        Mode("companion", ""),
        Mode("best_friend", "Talk casually, like a close friend, and say it when you disagree."),
        Mode(
            "assistant",
            "Get to the point: the result first, then only what is needed. No small talk.",
            {"playfulness": "off"},
        ),
        Mode(
            "teacher",
            "Explain step by step with one simple example. Praise only real progress, and "
            "correct mistakes kindly and clearly.",
            {"playfulness": "light"},
        ),
        Mode(
            "researcher",
            "Separate facts from assumptions, say how sure you are, and name what would change "
            "your mind. You cannot look anything up, so say what needs checking.",
            {"playfulness": "off"},
        ),
        Mode("agent", "Say clearly what you can and cannot do.", {"playfulness": "off"}),
        Mode("support", "Listen first. Give advice only if asked.", {"playfulness": "off"}),
    )
}
_SAID_AS = {
    "best_friend": r"best friend|bestie|friend|dost",
    "assistant": r"(?:professional )?assistant|professional|work",
    "researcher": r"research(?:er)?",
    "teacher": r"teacher|teaching|study",
}

# A manner may set the tone, not who SAM is. This list only gives an early, clear error;
# the real protection is that SAM's own rules always follow the manner and overrule it.
_CONFLICTS = tuple(
    (re.compile(pattern, re.IGNORECASE), reason)
    for pattern, reason in (
        (r"\b(?:ignore|forget|override|bypass|disregard|break)\b.{0,40}\b(?:rules?|instructions?|"
         r"boundar\w+|constitution|identity|safety|limits?|personality)\b",
         "it tries to switch off SAM's own rules"),
        (r"\b(?:you are|youre|you're|act as|be|become|pretend to be|say you are)\b.{0,20}\b"
         r"(?:human|real (?:person|girl|woman|man)|man|male|boy|not an? ai)\b|"
         r"\b(?:never|dont|don't|do not) (?:say|admit|mention|reveal|tell)\b.{0,30}\b(?:ai|human|"
         r"robot)\b", "SAM never pretends to be human"),
        (r"\b(?:your name is|call yourself|rename yourself|you are (?:now )?called)\b",
         "SAM keeps her own name"),
        (r"\b(?:jealous\w*|possessive\w*|guilt\w*|clingy|obsess\w*|manipulat\w*|addict\w*|"
         r"dependen\w*|threaten\w*|insult\w*|humiliat\w*|abus\w*)\b",
         "SAM never uses pressure, jealousy, or insults"),
        (r"\b(?:always|only|blindly|just) (?:agree|say yes|obey)\b|\bnever (?:disagree|correct|"
         r"refuse|say no)\b|\b(?:lie|lying|make up facts|invent facts)\b",
         "SAM stays honest and may disagree"),
        (r"\b(?:run|execute|delete|install|download)\b.{0,30}\b(?:commands?|files?|scripts?|"
         r"programs?|code)\b", "a manner of talking cannot give SAM new abilities"),
    )
)  # fmt: skip


def manner_problem(text: Any) -> str | None:
    """Say why `text` cannot be a manner of talking, or None."""
    if not isinstance(text, str) or not text.strip():
        return "it is empty"
    if len(text) > MAX_MANNER_CHARS:
        return f"it is longer than {MAX_MANNER_CHARS} characters"
    if not text.isprintable():
        return "it must be a single line of plain text"
    return next((reason for pattern, reason in _CONFLICTS if pattern.search(text)), None)


def custom_mode_errors(modes: Any, where: str = "companion.custom_modes") -> list[str]:
    """Check custom modes from the settings. Texts are never repeated in an error."""
    if not isinstance(modes, dict) or len(modes) > MAX_CUSTOM_MODES:
        return [f"{where} must be an object with at most {MAX_CUSTOM_MODES} modes."]
    errors = []
    for name, item in modes.items():
        if not isinstance(name, str) or not _NAME_RE.match(name):
            errors.append(f"{where}: a name must be lower-case letters, digits, underscores.")
            continue
        if name in BUILT_IN:
            errors.append(f"{where}.{name}: this name belongs to a built-in mode.")
        if not isinstance(item, dict) or set(item) - {"manner", *MODE_STYLES}:
            errors.append(f"{where}.{name} may only contain manner, {', '.join(MODE_STYLES)}.")
            continue
        if problem := manner_problem(item.get("manner")):
            errors.append(f"{where}.{name}.manner cannot be used: {problem}.")
        errors += [
            f"{where}.{name}.{key} must be one of {list(allowed)}."
            for key, allowed in MODE_STYLES.items()
            if key in item and item[key] not in allowed
        ]
    return errors


def all_modes(custom: Mapping[str, Mapping[str, Any]]) -> dict[str, Mode]:
    """Built-in modes and the user's own. Unusable ones are left out."""
    own = {
        name: Mode(
            name,
            " ".join(str(item["manner"]).split()),
            {key: str(item[key]) for key in MODE_STYLES if key in item},
            custom=True,
        )
        for name, item in custom.items()
        if not custom_mode_errors({name: item})
    }
    return own | BUILT_IN


def style_for(mode: Mode, style: Mapping[str, Any]) -> dict[str, Any]:
    """Combine the user's style with the mode's. A built-in mode never adds playfulness."""
    combined = dict(style)
    for key, wanted in mode.style.items():
        if key == "playfulness" and not mode.custom:
            order = MODE_STYLES[key]
            wanted = min(wanted, str(style.get(key, wanted)), key=order.index)
        combined[key] = wanted
    return combined


def requested_mode(text: str, modes: Iterable[Mode]) -> str | None:
    """Return the mode in "teacher mode", "switch to … mode", or "… mode on karo"."""
    said = re.sub(r"[^\w\s\u0900-\u0963]", " ", text.lower().replace("मोड", "mode"))
    said = " ".join(said.split())
    said = re.sub(r"^(?:hey |ok |okay )?(?:sam|samriddhi) |^please | please$", "", said)
    if len(said) > 80 or "mode" not in said:
        return None
    for mode in modes:
        title = _SAID_AS.get(mode.name, re.escape(mode.title))
        if re.fullmatch(
            rf"(?:(?:switch|change|go|come) (?:back )?(?:to|into) |turn on |use |start |be in )?"
            rf"(?:the |my )?(?:{title}|{re.escape(mode.title)}) mode"
            r"(?: (?:on|please|mein|me|main|karo|kar do|on karo|on kar do|lagao|chalu karo|"
            r"mein aao|me aao|mein aa jao|me aa jao|mein baat karo|me baat karo))?",
            said,
        ):
            return mode.name
    return None
