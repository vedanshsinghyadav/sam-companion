"""Catches a language model that says it opened an app, is about to, or was given permission.

A model can only write text. What really happens on the PC is told by fixed sentences, so such
a claim in a model's answer is never true. Small models make it anyway, whatever the prompt says.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

# Only talk about these is checked, so other answers reach the user without any delay.
_PC_TALK_RE = re.compile(
    r"\b(?:open|close|launch|allow|khol|band kar)|खोल|बंद कर|ओपन|अलाउ|इजाज़त|इजाजत|अनुमति",
    re.I,
)
_SENTENCE_RE = re.compile(r"[.!?।…]+[\"')\]*_]*\s+|\n+")
_NOT_RE = re.compile(r"\b(?:not|cannot|never|unable|nahi|nahin|nai)\b|n[’']t\b|नहीं|नही", re.I)
_APP = (
    r"(?:notepad|calculator|chrome|edge|vs code|visual studio code|word|excel|powerpoint|spotify|"
    r"discord|steam|opera|whatsapp|telegram|outlook|paint|youtube|gmail|github|vlc|app|"
    r"application|browser|website|नोटपैड|कैलकुलेटर|ऐप|ब्राउज़र|वेबसाइट|यूट्यूब)"
)
_NOW = (
    # "I'm opening Opera", "I can open it", "Would you like me to open Opera?"
    r"\bI(?:[’'](?:m|ll)| am| will| can| could| shall)?(?: \w+){0,3} "
    r"(?:open|close|launch|opening|closing|launching)\b",
    r"\b(?:want|like|let) me (?:to )?(?:open|close|launch)\b",
    r"\bshall I (?:open|close|launch)\b",
    rf"^(?:okay,? |sure,? )?(?:opening|closing|launching)\b.*\b{_APP}\b",
    # "You have allowed Opera"
    r"\byou(?:[’']ve| have|[’']re| are)?(?: \w+)? (?:allowed|allowing)\b",
    r"\byou(?:[’']ve| have)?(?: \w+)? (?:gave|given)(?: me)? permission\b",
    r"(?:खोल|बंद कर)(?:ती| रही| देती| सकती) (?:हूँ|हूं)|खोलूँ|खोलूं|(?:खोल|बंद कर) (?:दूँ|दूं)",
    r"(?:इजाज़त|इजाजत|अनुमति) (?:दे दी|दी)",
    r"\b(?:khol|band kar)(?:ti| rahi| deti| sakti) h(?:oo|u)n?\b|\bkholu+n",
    r"\b(?:khol|band kar) ?d(?:oo|u)n|\b(?:ijazat|permission) (?:de di|di)\b",
)
_DONE = (
    r"\bI(?:[’']ve| have)?(?: \w+){0,2} (?:opened|closed|launched)\b",
    rf"\b{_APP}\b.* (?:is|has been) (?:now )?(?:open|opened|closed|launched)\b",
    r"(?:मैंने|मैने)\s.*(?:खोल|बंद कर) (?:दिया|दी)",
    rf"{_APP}.*(?:खुल|बंद हो) (?:गया|गई|रहा|रही)",
    r"\bmai?ne\b.*\b(?:khol|band kar) (?:diya|di)\b",
    rf"\b{_APP}\b.*\b(?:khul|band ho) (?:gaya|gayi|raha|rahi)\b",
)
_NOW_RE = re.compile("|".join(_NOW), re.I)
_DONE_RE = re.compile("|".join(_DONE), re.I)


def about_the_pc(messages: Iterable[str]) -> bool:
    """True if one of the user's last messages may have been a request for the PC."""
    return any(_PC_TALK_RE.search(text) for text in messages)


def is_false_claim(sentence: str, *, acted: bool = False) -> bool:
    """`acted`: something really was done in this conversation, so "I opened it" can be true."""
    if _NOT_RE.search(sentence):
        return False
    return bool(_NOW_RE.search(sentence) or (not acted and _DONE_RE.search(sentence)))


def without_false_claims(
    pieces: Iterable[str], correction: str, *, acted: bool = False
) -> Iterator[str]:
    """Pass whole sentences on. The first false claim is replaced, and the rest is dropped."""
    waiting = ""
    for piece in pieces:
        waiting += piece
        while end := _SENTENCE_RE.search(waiting):
            sentence, waiting = waiting[: end.end()], waiting[end.end() :]
            if is_false_claim(sentence, acted=acted):
                yield correction
                return
            yield sentence
    if waiting:
        yield correction if is_false_claim(waiting, acted=acted) else waiting
