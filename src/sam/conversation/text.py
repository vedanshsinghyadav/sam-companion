"""Clean up generated text: hidden reasoning, and what can be spoken aloud."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator

_THINK_OPEN, _THINK_CLOSE = "<think>", "</think>"
_SENTENCE_END_RE = re.compile(r"[.!?।॥…]+[\"')\]*_]*\s+|\n+")
_LIST_MARK_RE = re.compile(r"^\s*(?:[-*•#>]+|\d{1,2}[.)])\s+")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MAX_SPOKEN = 200
_KEPT_MARKS = set(".,!?;:'\"()-%/&+=।॥ ")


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


def speakable(text: str) -> str:
    """Remove formatting, emoji, and letters that the voice engines cannot pronounce."""
    text = _LINK_RE.sub(r"\1", _LIST_MARK_RE.sub("", text)).replace("*", "").replace("`", "")
    kept = "".join(char if _pronounced(char) else " " for char in text)
    return " ".join(kept.split()) if any(char.isalnum() for char in kept) else ""


def _pronounced(char: str) -> bool:
    if char in _KEPT_MARKS or char.isdigit() or "\u0900" <= char <= "\u097f":
        return True
    return char.isalpha() and unicodedata.name(char, "").startswith("LATIN")


def sentences(pieces: Iterable[str]) -> Iterator[str]:
    """Group streamed text into speakable sentences as soon as each one is complete."""
    waiting = ""
    for piece in pieces:
        waiting += piece
        while True:
            end = _sentence_end(waiting)
            if end is None:
                break
            ready, waiting = waiting[:end], waiting[end:]
            if spoken := speakable(ready):
                yield spoken
    if spoken := speakable(waiting):
        yield spoken


def _sentence_end(text: str) -> int | None:
    start = 0
    while match := _SENTENCE_END_RE.search(text, start):
        # "1. " starts a list item and "Dr. " a name; neither ends a sentence.
        if text[: match.end()].strip(" .)#*-\n").isdigit() or text[: match.start()].endswith(
            ("Dr", "Mr", "Mrs", "Ms", "vs", "e.g", "i.e")
        ):
            start = match.end()
            continue
        return match.end()
    if len(text) > _MAX_SPOKEN:
        cut = max(text.rfind(mark, 0, _MAX_SPOKEN) for mark in (", ", "; ", " "))
        return cut + 1 if cut > 0 else _MAX_SPOKEN
    return None
