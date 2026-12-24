"""What a message asks for, decided by plain rules before any language model runs.

Only cases that must not depend on a model are here: starting over, saving a memory, and
follow-ups that point to something that was never said.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Intent(Enum):
    TALK = "talk"  # Stands on its own.
    FOLLOW_UP = "follow_up"  # Needs what was said before.
    RESET = "reset"
    REMEMBER = "remember"
    RECALL = "recall"  # "What do you remember about me?"
    YES = "yes"
    NO = "no"


@dataclass(frozen=True, slots=True)
class Understood:
    intent: Intent
    detail: str = ""  # For REMEMBER: what to remember.
    needs_context: bool = False  # Makes no sense as the first message of a conversation.


def _exact(*phrases: str) -> re.Pattern[str]:
    return re.compile(rf"(?:{'|'.join(phrases)})", re.IGNORECASE)


_CALL_RE = re.compile(r"^(?:hey |hi |ok |okay )?(?:sam|samriddhi|समृद्धि|सैम)[\s,!.:]+", re.I)
_RESET = _exact(
    r"(?:let'?s )?start (?:over|again|a new (?:chat|conversation|topic))",
    r"new (?:chat|conversation)",
    r"(?:clear|reset|forget) (?:this|the|our) (?:chat|conversation)",
    r"na(?:y|yi|yee|i) (?:baat|baatcheet|chat|conversation)(?: (?:shuru )?kar(?:o|te hain|ein))?",
    r"(?:yeh|is|ye) (?:baat|baatcheet|chat|conversation) (?:ko )?bhool jao",
    r"नई (?:बात|बातचीत|चैट)(?: (?:शुरू )?कर(?:ो|ें|ते हैं))?",
    r"(?:यह|इस|ये) (?:बात|बातचीत|चैट) (?:को )?भूल जाओ",
)
_REMEMBER = (
    re.compile(r"(?:please )?remember (?:that |this[:,]? )?(?P<what>.+)", re.I | re.S),
    re.compile(r"(?:please )?(?:yeh |ye )?yaad rakh(?:na|o|iye|iyega)[,:]?(?: ki)? (?P<what>.+)",
               re.I | re.S),
    re.compile(r"(?:कृपया )?(?:यह |ये )?याद रख(?:ना|ो|िए|िएगा)[,:]?(?: कि)? (?P<what>.+)", re.S),
    re.compile(r"(?P<what>.+?)[,.]? (?:yeh |ye |isko |ise )?yaad rakh(?:na|o|iye)", re.I | re.S),
    re.compile(r"(?P<what>.+?)[,।]? (?:यह |ये |इसको |इसे )?याद रख(?:ना|ो|िए)", re.S),
)
# "Remember when we…" and "remember to…" are talk and a reminder, not a fact to keep.
_NOT_A_FACT_RE = re.compile(r"(?:when|how|to|the time|me)\b", re.I)
_RECALL = _exact(
    r"what do you (?:remember|know) about me",
    r"what (?:have you|did you) (?:remembered?|saved?)(?: about me)?",
    r"(?:tumhe|tumhein|aapko|tujhe) (?:mere baare (?:mein|me) )?kya(?: kya)? yaad hai",
    r"(?:तुम्हें|आपको|तुझे) (?:मेरे बारे में )?क्या(?: क्या)? याद है",
)
_YES = _exact(
    "yes", "yeah", "yep", "sure", "ok", "okay", "yes please", "do it", "haan?", "ha", "haanji",
    "haan ji", "ji haan?", "theek hai", "kar do", "haan kar do", "हाँ", "हां", "जी हाँ", "जी हां",
    "हाँ जी", "ठीक है", "कर दो", "हाँ कर दो",
)
_NO = _exact(
    "no", "nope", "no thanks", "don'?t", "cancel", "nahi", "nahin", "mat karo", "rehne do",
    "नहीं", "मत करो", "रहने दो", "नहीं नहीं",
)
# Words that point back to something, and short questions that lean on an earlier topic.
_POINTER_RE = re.compile(
    r"\b(?:it|its|that|this|them|those|these|they|former|latter|both|one|iska|iski|iske|isko|"
    r"isse|uska|uski|uske|usko|unka|dono|donon|wahi|yahi)\b|"
    r"(?:^|\s)(?:इसका|इसकी|इसके|इसको|इसे|इससे|उसका|उसकी|उसके|उसको|उसे|उनका|दोनों|वही|यही)(?=\s|$)",
    re.I,
)
_LEANING = _exact(
    r"(?:please )?(?:give|show|tell) (?:me )?(?:an?|one|another|some|more)(?: \w+)? "
    r"(?:examples?|details?)",
    r"(?:please )?(?:give|show|tell) me (?:more|another(?: one)?|one more|some more)",
    r"(?:please )?(?:explain|compare|translate|summari[sz]e|repeat|simplify) "
    r"(?:it|this|that|them|these|those|both)\b.*",
    r"(?:iska|iski|iske|isko|uska|uski|uske|usko|unka)\b.*",
    r"(?:इसका|इसकी|इसके|इसको|उसका|उसकी|उसके|उसको|उनका)(?:\s.*)?",
    r"(?:one |an? )?(?:another )?examples?(?: please)?",
    r"(?:which|what|who) (?:one )?(?:is|are|was) (?:the )?(?:faster|slower|better|worse|easier|"
    r"harder|best|cheaper|bigger|smaller|first|second|newer|older)(?: one)?",
    r"(?:but |and |so )?(?:why|how|how so|why not|then what|what else|what next)",
    r"(?:explain|say|tell me) (?:more|again|in (?:simple|easy|short)\b.*|simply|briefly)",
    r"(?:continue|go on|keep going|carry on|more)(?: please)?",
    r"(?:ek |aur |koi )?(?:aur )?(?:\w+ )?(?:example|udaharan) (?:do|dijiye|batao|dikhao)",
    r"(?:aur|thoda aur|phir se|fir se|dobara|aage)(?: (?:batao|bolo|samjhao|sunao))?",
    r"(?:kyun|kyu|kyon|kaise|phir|fir)(?: (?:hai|nahi|hota hai))?",
    r"(?:kaun ?sa|kaun|konsa) (?:zyada )?(?:fast|better|best|accha|tez|aasan|sasta)(?: hai)?",
    r"(?:simple|aasan|short) (?:mein|me|bhasha mein) (?:samjhao|batao)",
    r"(?:एक |और |कोई )?(?:और )?(?:उदाहरण|एग्जांपल) (?:दो|दीजिए|बताओ)",
    r"(?:और|थोड़ा और|फिर से|दोबारा|आगे)(?: (?:बताओ|बोलो|समझाओ|सुनाओ))?",
    r"(?:क्यों|कैसे|फिर)(?: (?:है|नहीं|होता है))?",
    r"कौन ?सा (?:ज़्यादा |ज्यादा )?(?:तेज़|तेज|बेहतर|अच्छा|आसान|सस्ता)(?: है)?",
)
_UNFINISHED_RE = re.compile(
    r"(?:\b(?:and|or|but|because|so that|if|the|an|than|aur|ya|lekin|kyunki|agar|ki|matlab)|"
    r"(?:^|\s)(?:और|या|लेकिन|क्योंकि|अगर|कि|मतलब)|\.{3}|…|,|-)[\s.…,-]*$",
    re.I,
)


def understand(text: str) -> Understood:
    """Classify one message. The words themselves are never changed or logged."""
    core = _CALL_RE.sub("", text.strip())
    bare = core.strip(" \t\n.!?,।…").strip()
    for pattern, intent in (
        (_RESET, Intent.RESET),
        (_RECALL, Intent.RECALL),
        (_YES, Intent.YES),
        (_NO, Intent.NO),
    ):
        if pattern.fullmatch(bare):
            return Understood(intent)
    if not core.rstrip().endswith("?"):
        for pattern in _REMEMBER:
            found = pattern.fullmatch(bare)
            if found and not _NOT_A_FACT_RE.match(found["what"]):
                return Understood(Intent.REMEMBER, found["what"].strip(" ,:"))
    if _LEANING.fullmatch(bare):
        return Understood(Intent.FOLLOW_UP, needs_context=True)
    if _POINTER_RE.search(bare) and len(bare.split()) <= 12:
        return Understood(Intent.FOLLOW_UP)
    return Understood(Intent.TALK)


def is_unfinished(text: str) -> bool:
    """True if speech seems to stop in the middle, as in "Explain Python and"."""
    return bool(_UNFINISHED_RE.search(text.strip()))
