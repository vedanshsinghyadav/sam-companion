"""Wake phrases: the built-in ones, the user's changes, and the checks they must pass."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sam.voice.errors import VoiceInputError

MODEL_ID = "kws-zipformer-zh-en-3M-2025-12-20"
LEXICON = "en.phone"  # English words and their sounds.
_PHRASE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}\Z")
_VOWEL_RE = re.compile(r"\d$")
MIN_SOUNDS = 3
MAX_SAVED = 20
_VOWELS = "AA AE AH AO AW AY EH ER EY IH IY OW OY UH UW"
_CONSONANTS = "B CH D DH F G HH JH K L M N NG P R S SH T TH V W Y Z ZH"
# Every sound a phrase may use: English consonants, and vowels with a stress digit.
SOUNDS = frozenset(_CONSONANTS.split()) | {f"{v}{n}" for v in _VOWELS.split() for n in "012"}


@dataclass(frozen=True, slots=True)
class WakePhrase:
    """One way to call SAM. `sounds` are ARPAbet pronunciations, such as `S AE1 M`."""

    phrase_id: str
    text: str
    sounds: tuple[str, ...]
    threshold: float
    boost: float = 1.5
    language: str = "hi"
    enabled: bool = False
    model: str = MODEL_ID
    note: str = ""


# The model knows English and Chinese sounds only. The Hindi names use the sounds it was
# measured to hear when synthetic Hindi and English voices said them.
_SAMRIDDHI = (
    "S AH1 M D IH1 D IY0",
    "S AH1 M R IH1 D IY0",
    "S AH1 M G R IH1 D IY0",
    "S AH1 M D IH1 T IY0",
    "S AH1 M B AA2 D IY0",
)
_COMMON = "An everyday word: SAM may wake up when it is used in normal talk."
BUILTIN_PHRASES = {
    phrase.phrase_id: phrase
    for phrase in (
        WakePhrase("sam", "SAM", ("S AE1 M",), 0.05, enabled=True),
        WakePhrase(
            "samriddhi", "Samriddhi", _SAMRIDDHI, 0.1, note="Also reacts to 'somebody'."
        ),
        WakePhrase(
            "hey_samriddhi",
            "Hey Samriddhi",
            tuple(f"HH EY1 {sounds}" for sounds in _SAMRIDDHI),
            0.1,
            boost=2.5,
            enabled=True,
        ),
        WakePhrase("baby", "Baby", ("B EY1 B IY0",), 0.1, language="en", note=_COMMON),
        WakePhrase(
            "baccha",
            "Baccha",
            ("B AH1 T JH AY1", "B AH1 T Y AE1", "B AH1 T JH ER1"),
            0.1,
            note=_COMMON,
        ),
        WakePhrase(
            "sunna",
            "Sunna",
            ("S UW1 N AY1", "S OW1 N AW1", "S AH1 N N AY1", "S UW1 N AA1"),
            0.1,
            note=_COMMON,
        ),
        WakePhrase(
            "sunooo", "Sunooo", ("S UW1 N OW1", "S OW1 N OY1"), 0.1, note=_COMMON
        ),
    )
}


def phrases_from_config(saved: dict[str, dict[str, Any]]) -> list[WakePhrase]:
    """Combine the built-in phrases with the validated `voice.wake.phrases` section.

    The config holds only what the user changed or added, so an update can improve a
    built-in pronunciation without touching the user's choices.
    """
    found = dict(BUILTIN_PHRASES)
    for phrase_id, item in saved.items():
        base = found.get(phrase_id) or WakePhrase(phrase_id, phrase_id, (), 0.1, model="unknown")
        changes = dict(item)
        if "sounds" in changes:
            changes["sounds"] = tuple(changes["sounds"])
        found[phrase_id] = replace(base, **changes)
    return list(found.values())


def look_up_sounds(text: str, models_dir: Path) -> str | None:
    """Find the sounds of an English phrase in the model's word list, or return None."""
    words = text.upper().split()
    found: dict[str, str] = {}
    with (models_dir / MODEL_ID / LEXICON).open(encoding="utf-8") as lines:
        for line in lines:
            word, _, sounds = line.strip().partition(" ")
            if word in words and word not in found and set(sounds.split()) <= SOUNDS:
                found[word] = sounds
    return " ".join(found[w] for w in words) if words and all(w in found for w in words) else None


def phrase_problem(phrase_id: str, sounds: Iterable[str]) -> str | None:
    """Explain why a phrase cannot be used, or return None if it can.

    This must run before the engine sees a phrase: an unknown sound makes the engine end
    the whole program instead of raising an error.
    """
    if not _PHRASE_ID_RE.match(phrase_id):
        return "the name must be 2-32 lower-case letters, digits, or underscores"
    pronunciations = list(sounds)
    if not pronunciations:
        return "it has no pronunciation"
    for pronunciation in pronunciations:
        parts = pronunciation.split(" ")  # Not split(): a line break must not pass.
        unknown = sorted(set(parts) - SOUNDS)
        if unknown:
            return f"unknown sound(s): {', '.join(unknown[:5])}"
        if len(parts) < MIN_SOUNDS or not any(_VOWEL_RE.search(p) for p in parts):
            return f"each pronunciation needs at least {MIN_SOUNDS} sounds, one of them a vowel"
        if len(parts) > 30:
            return "the pronunciation is too long"
    return None


def usable_phrases(phrases: Iterable[WakePhrase]) -> tuple[list[WakePhrase], dict[str, str]]:
    """Split enabled phrases into usable ones and `{phrase id: reason it is unusable}`."""
    usable, problems = [], {}
    taken: dict[str, str] = {}
    for phrase in phrases:
        if not phrase.enabled:
            continue
        problem = phrase_problem(phrase.phrase_id, phrase.sounds)
        if phrase.model != MODEL_ID:
            problem = f"it was made for model '{phrase.model}', but SAM uses '{MODEL_ID}'"
        clash = next((taken[s] for s in phrase.sounds if s in taken), None)
        if clash:
            problem = f"it sounds the same as '{clash}'"
        if problem:
            problems[phrase.phrase_id] = problem
            continue
        taken.update(dict.fromkeys(phrase.sounds, phrase.phrase_id))
        usable.append(phrase)
    return usable, problems


# Changes to the saved section. Each returns a new dict, so a refused change saves nothing.

Saved = dict[str, dict[str, Any]]


def _require_known(saved: Saved, phrase_id: str) -> None:
    if phrase_id not in BUILTIN_PHRASES and phrase_id not in saved:
        raise VoiceInputError(f"There is no wake phrase '{phrase_id}'. See: sam voice wake list")


def add_phrase(
    saved: Saved, phrase_id: str, text: str, sounds: list[str], threshold: float = 0.1
) -> Saved:
    """Add a phrase, switched off until the user enables it."""
    if phrase_id in BUILTIN_PHRASES or phrase_id in saved:
        raise VoiceInputError(f"The wake phrase '{phrase_id}' already exists.")
    problem = phrase_problem(phrase_id, sounds)
    if problem:
        raise VoiceInputError(f"'{phrase_id}' cannot be a wake phrase: {problem}.")
    for other in phrases_from_config(saved):
        if set(other.sounds) & set(sounds):
            raise VoiceInputError(f"'{phrase_id}' sounds the same as '{other.phrase_id}'.")
    if len(saved) >= MAX_SAVED:
        raise VoiceInputError(f"There can be at most {MAX_SAVED} saved wake phrases.")
    entry = {"text": text, "sounds": sounds, "threshold": threshold}
    return saved | {phrase_id: entry | {"enabled": False, "model": MODEL_ID}}


def remove_phrase(saved: Saved, phrase_id: str) -> Saved:
    _require_known(saved, phrase_id)
    if phrase_id in BUILTIN_PHRASES:
        raise VoiceInputError(f"'{phrase_id}' is built in; turn it off with 'disable' instead.")
    return {key: value for key, value in saved.items() if key != phrase_id}


def set_phrase_enabled(saved: Saved, phrase_id: str, enabled: bool) -> Saved:
    """Switch one phrase; one that cannot work is refused instead of being saved as on."""
    _require_known(saved, phrase_id)
    changed = saved | {phrase_id: saved.get(phrase_id, {}) | {"enabled": enabled}}
    if enabled:
        problem = usable_phrases(phrases_from_config(changed))[1].get(phrase_id)
        if problem:
            raise VoiceInputError(f"'{phrase_id}' cannot be enabled: {problem}.")
    return changed
