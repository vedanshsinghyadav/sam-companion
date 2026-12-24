"""Clean up generated text: hidden reasoning, and what can be spoken aloud."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator

_THINK_OPEN, _THINK_CLOSE = "<think>", "</think>"
_SENTENCE_END_RE = re.compile(r"[.!?।॥…]+[\"')\]*_]*\s+|\n+")
_LIST_MARK_RE = re.compile(r"^\s*[-*•#>]+\s+")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MAX_SPOKEN = 200
# Where the first sentence may be cut, so that speech can start before all of it is ready.
_FIRST_PAUSE_RE = re.compile(r"(?<=\S)[,;:]\s+")
_FIRST_JOIN_RE = re.compile(
    r"\s+(?=(?:and|but|because|which|while|so that|aur|lekin|kyunki|और|लेकिन|क्योंकि|ताकि)\s)",
    re.IGNORECASE,
)
_FIRST_PAUSE_AT, _FIRST_JOIN_AT = 5, 30
# After an opener as short as "Sure," the next piece may be cut early too.
_FIRST_CHARS = 12
_KEPT_MARKS = set(".,!?;:'\"()-%/&+=।॥ ")
_MONEY_RE = re.compile(r"([₹$€£])\s?(\d(?:[\d,.]*\d)?)")
# English and Hindi names of symbols that the voices would leave out.
_MONEY = {
    "₹": ("rupees", "रुपये"),
    "$": ("dollars", "डॉलर"),
    "€": ("euros", "यूरो"),
    "£": ("pounds", "पाउंड"),
}
_SYMBOLS = (
    (re.compile(r"\b([CF])#"), r"\1 sharp", r"\1 sharp"),
    (re.compile(r"\s?°\s?C\b"), " degrees Celsius", " डिग्री सेल्सियस"),
    (re.compile(r"\s?°"), " degrees", " डिग्री"),
    (re.compile(r"\s?×\s?"), " times ", " गुणा "),
    (re.compile(r"\s?÷\s?"), " divided by ", " भाग "),
    (re.compile(r"(?<=\w) ?[<] ?(?=\w)"), " is less than ", " is less than "),
    (re.compile(r"(?<=\w) ?[>] ?(?=\w)"), " is greater than ", " is greater than "),
)
_TITLE_RE = re.compile(r"(?:^|[\s(])(?:Dr|Mr|Mrs|Ms|Prof|St|Sr|Jr|vs|e\.g|i\.e|U\.S|U\.K)$")
_BEFORE_NUMBER_RE = re.compile(r"(?:^|[\s(])(?:Rs|No|Fig)$", re.IGNORECASE)
_TIME_RE = re.compile(r"(?:^|[\s\d])[ap]\.m$", re.IGNORECASE)


def without_thinking(pieces: Iterable[str]) -> Iterator[str]:
    """Drop `<think>…</think>`, also when a tag is split over several pieces."""
    waiting, hidden = "", False
    for piece in pieces:
        waiting += piece
        while True:
            tag = _THINK_CLOSE if hidden else _THINK_OPEN
            before, found, after = waiting.partition(tag)
            if not found:
                break
            if before and not hidden:
                yield before
            waiting, hidden = after, not hidden
        # Keep back only what could be the start of the next tag.
        keep = next((n for n in range(len(tag) - 1, 0, -1) if waiting.endswith(tag[:n])), 0)
        ready, waiting = waiting[: len(waiting) - keep], waiting[len(waiting) - keep :]
        if ready and not hidden:
            yield ready
    if waiting and not hidden:
        yield waiting


def speakable(text: str, *, hindi: bool = False) -> str:
    """Remove formatting, emoji, and letters that the voice engines cannot pronounce."""
    text = _LINK_RE.sub(r"\1", _LIST_MARK_RE.sub("", text)).replace("*", "").replace("`", "")
    text = _MONEY_RE.sub(lambda m: f"{m[2]} {_MONEY[m[1]][hindi]}", text)
    for pattern, in_english, in_hindi in _SYMBOLS:
        text = pattern.sub(in_hindi if hindi else in_english, text)
    kept = "".join(char if _pronounced(char) else " " for char in text)
    return " ".join(kept.split()) if any(char.isalnum() for char in kept) else ""


def _pronounced(char: str) -> bool:
    if char in _KEPT_MARKS or char.isdigit() or "\u0900" <= char <= "\u097f":
        return True
    return char.isalpha() and unicodedata.name(char, "").startswith("LATIN")


def sentences(
    pieces: Iterable[str], *, hindi: bool = False, quick_start: bool = False
) -> Iterator[str]:
    """Group streamed text into speakable sentences as soon as each one is complete.

    With `quick_start` the first one may end at a natural pause inside a sentence.
    """
    waiting, first, said = "", quick_start, 0
    for piece in pieces:
        waiting += piece
        while True:
            end = _sentence_end(waiting) or (_first_pause(waiting) if first else None)
            if end is None:
                break
            ready, waiting = waiting[:end], waiting[end:]
            if spoken := speakable(ready, hindi=hindi):
                said += len(spoken)
                first = first and said < _FIRST_CHARS
                yield spoken
    if spoken := speakable(waiting, hindi=hindi):
        yield spoken


def _first_pause(text: str) -> int | None:
    for pattern, at_least in ((_FIRST_PAUSE_RE, _FIRST_PAUSE_AT), (_FIRST_JOIN_RE, _FIRST_JOIN_AT)):
        for found in pattern.finditer(text, at_least):
            before = text[: found.start()]
            if before.count("[") <= before.count("]"):  # Not inside the name of a link.
                return found.end()
    return None


def _sentence_end(text: str) -> int | None:
    start = 0
    while match := _SENTENCE_END_RE.search(text, start):
        # "1. " starts a list item and "Dr. " a name; neither ends a sentence.
        before, after = text[: match.start()], text[match.end() :]
        if text[match.start()] != "\n" and (
            text[: match.end()].strip(" .)#*-\n").isdigit() or _TITLE_RE.search(before)
        ):
            start = match.end()
            continue
        by_number, by_time = _BEFORE_NUMBER_RE.search(before), _TIME_RE.search(before)
        if by_number or by_time:
            if not after:  # The next piece decides.
                return None
            if after[0].isdigit() if by_number else after[0].islower():
                start = match.end()
                continue
        return match.end()
    if len(text) > _MAX_SPOKEN:
        cut = max(text.rfind(mark, 0, _MAX_SPOKEN) for mark in (", ", "; ", " "))
        return cut + 1 if cut > 0 else _MAX_SPOKEN
    return None
