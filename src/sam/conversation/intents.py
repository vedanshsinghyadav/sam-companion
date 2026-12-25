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
    FORGET = "forget"  # "Forget that I like tea."
    IDENTITY = "identity"  # "Are you human?"
    MODEL = "model"  # "Which AI model are you?", "Who made you?"


@dataclass(frozen=True, slots=True)
class Understood:
    intent: Intent
    detail: str = ""  # For REMEMBER: what to remember; empty means "what I just said".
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
def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_YAAD = r"yaad rakh(?:na|o|iyega|iye| ?lo| ?lena| ?lijiye)"
_YAAD_DEVANAGARI = r"याद रख(?:ना|ो|िएगा|िए| ?लो| ?लेना| ?लीजिए)"
_REMEMBER = (
    re.compile(r"(?:please )?remember[,:]? (?:that |this[,:]? )?(?P<what>.+)", re.I | re.S),
    re.compile(r"(?:please )?(?:don'?t|do not|never) forget that (?P<what>.+)", re.I | re.S),
    re.compile(rf"(?:please )?(?:yeh |ye )?{_YAAD}[,:]?(?: ki)? (?P<what>.+)", re.I | re.S),
    re.compile(rf"(?:कृपया )?(?:यह |ये )?{_YAAD_DEVANAGARI}[,:]?(?: कि)? (?P<what>.+)", re.S),
    re.compile(rf"(?P<what>.+?)[,.]? (?:yeh |ye |isko |ise |isse )?{_YAAD}", re.I | re.S),
    re.compile(rf"(?P<what>.+?)[,।]? (?:यह |ये |इसको |इसे )?{_YAAD_DEVANAGARI}", re.S),
)
# Also a request when it ends with a question mark.
_REMEMBER_POLITELY = re.compile(
    r"(?:can|could|will|would) you (?:please )?remember that (?P<what>.+)", re.I | re.S
)
_REMEMBER_THIS = _exact(
    r"(?:please |can you |could you )*remember (?:this|that|it)(?: please)?",
    rf"(?:haan,? |yeh |ye |isko |ise |isse |mujhe )*{_YAAD}",
    rf"(?:हाँ,? |हां,? |यह |ये |इसको |इसे )*{_YAAD_DEVANAGARI}",
)
# "Remember when we…", "remember to…", "remember that day", "yaad rakhna mushkil hai", and
# "kaise yaad rakhna" are talk, a reminder, or a question, not a fact to keep.
_NOT_A_FACT_RE = re.compile(
    r"(?:when|how|what|why|where|who|which|if|to|the time|me|day|time|night|trip|guy|girl|song|"
    r"movie|one)\b|"
    r"(?:\w+ )?(?:mushkil|muskil|zaroori|jaruri|aasan|asaan|hard|difficult|easy)\b|"
    r"(?:\S+ )?(?:मुश्किल|ज़रूरी|जरूरी|आसान)(?=\s|$)|"
    r".*\b(?:kaise|kyun|kyu|kyon)\b|(?:.*\s)?(?:कैसे|क्यों)(?=\s|$)|"
    r"(?:mujhe|mujhko|tum|tumhe|मुझे|तुम)$",
    re.I | re.S,
)
_ABOUT_ME = r"mere ba+re (?:mein|me|main)"
_YOU = r"(?:tumhe|tumhein|tumko|aapko|tujhe)"
_ABOUT_ME_DEVANAGARI = r"मेरे बारे में"
_YOU_DEVANAGARI = r"(?:तुम्हें|तुमको|आपको|तुझे)"
_RECALL = _exact(
    r"what do you (?:remember|know) about me",
    r"what do you remember",
    r"(?:do you|can you) remember (?:anything|something) about me",
    r"what (?:have you|did you) (?:remembered?|saved?)(?: about me)?",
    rf"(?:{_YOU}(?: {_ABOUT_ME})?|{_ABOUT_ME}(?: {_YOU})?) kya(?: kya)? (?:yaad|pata) hai",
    rf"(?:{_YOU_DEVANAGARI}(?: {_ABOUT_ME_DEVANAGARI})?|"
    rf"{_ABOUT_ME_DEVANAGARI}(?: {_YOU_DEVANAGARI})?) क्या(?: क्या)? (?:याद|पता) है",
)
_FORGET = (
    re.compile(r"(?:please )?forget (?:that |about )(?P<what>.+)", re.I | re.S),
    re.compile(r"(?:please )?forget (?P<what>(?:my|i|everything|all)\b.*)", re.I | re.S),
    re.compile(r"(?P<what>.+?)[,.]? (?:yeh |ye |isko |ise )?(?:bhool ja(?:o|na)|yaad mat rakh\w*)",
               re.I | re.S),
    re.compile(r"(?P<what>.+?)[,।]? (?:यह |ये |इसको |इसे )?(?:भूल जा(?:ओ|ना)|याद मत रख\S*)", re.S),
)
# "Forget about it", "sab bhool jao yaar", and "main … bhool jana chahta hoon" are only talk.
_NOT_A_NOTE_RE = re.compile(
    r"(?:.*\s)?(?:it|this|that|him|her|them|you|me|how|what|when|yeh|ye|isko|ise|usko|usse|use|"
    r"us|tum|"
    r"mujhe|यह|ये|इसे|इसको|उसे|उसको|तुम|मुझे)$|(?:him|her|them)\b",
    re.I,
)
EVERYTHING_RE = re.compile(
    r"(?:everything|all|sab ?kuch|sab|सब ?कुछ|सब)(?: (?:about me|you know.*|my notes|mere ba+re "
    r"(?:mein|me)|मेरे बारे में))?",
    re.I,
)
_IDENTITY = _exact(
    r"(?:who|what) are you(?: really| exactly)?",
    r"what(?:'?s| is) your name",
    r"are you (?:really |actually )?(?:an? )?(?:human|real|real person|person|ai|robot|bot|"
    r"machine)(?: or (?:an? )?(?:human|real|person|ai|robot|bot|machine))?",
    r"(?:kya )?(?:tum|aap) (?:sach mein |ek |asli |real )*(?:insaan|human|ai|robot|real|asli|"
    r"machine|ladki)(?: ya (?:ek )?(?:insaan|human|ai|robot|machine))? (?:ho|hain)",
    r"(?:tum|aap) (?:kaun|kya) (?:ho|hain)",
    r"(?:tumhara|aapka) naam(?: kya)?(?: hai)?",
    r"(?:क्या )?(?:तुम|आप) (?:सच में |एक |असली )*(?:इंसान|इन्सान|एआई|रोबोट|असली|मशीन|लड़की)"
    r"(?: या (?:एक )?(?:इंसान|इन्सान|एआई|रोबोट|मशीन))? (?:हो|हैं)",
    r"(?:तुम|आप) (?:कौन|क्या) (?:हो|हैं)",
    r"(?:तुम्हारा|आपका) नाम(?: क्या)?(?: है)?",
)
_MODEL_NAMES = r"(?:gemma|gemini|chat ?gpt|gpt|claude|llama|qwen|siri|alexa|google)"
_MODEL = _exact(
    r"(?:which|what) (?:ai |language |llm )?(?:model|llm|ai) (?:are you|do you (?:use|run on)|"
    r"is (?:this|running you))(?: using| running on)?",
    rf"are you (?:really |actually )?{_MODEL_NAMES}",
    r"who (?:made|created|built|developed|trained) you",
    rf"(?:kya )?(?:tum|aap) {_MODEL_NAMES} (?:ho|hain)",
    r"(?:tum|aap) (?:kaun ?s[aei]|konsa) (?:ai )?model (?:ho|hain|use karti (?:ho|hain))",
    r"(?:tumhe|aapko|tumko) (?:kisne|kis ne) banaya(?: hai)?",
    r"(?:तुम्हें|तुमको|आपको) किसने बनाया(?: है)?",
    r"(?:तुम|आप) (?:कौन ?सा|कौन ?सी) (?:एआई )?(?:मॉडल|मोडल) (?:हो|हैं)",
)
# Answers to "Should I remember this?". Words that may stand next to a yes or no are listed
# too; any other word makes the answer unclear, and unclear is never a yes.
_YES_WORDS = _words(
    "yes yeah yep yup yess sure ok okay alright haan han haa ha ji jee haanji bilkul zaroor "
    "zarur theek thik हाँ हां हा जी ठीक बिल्कुल ज़रूर जरूर"
)
_NO_WORDS = _words(
    "no nope nah nahi nahin nai na mat cancel dont never rehne नहीं नही ना मत रहने"
)
_BESIDE_WORDS = _words(
    "please pls plz thanks thank you do it that this save remember store keep go ahead of course "
    "definitely absolutely hai kar karo dijiye do de lo rakh rakho rakhna rakhlo yaad isko ise "
    "yeh ye कर करो दो दे दीजिए लो रख रखो रखना याद इसे इसको यह ये है प्लीज़ प्लीज धन्यवाद"
)
_YES_ALONE = _exact("do it", "save it", "remember it", "kar do", "rakh lo", "yaad rakh lo",
                    "yaad rakho", "कर दो", "रख लो", "याद रख लो", "याद रखो")
_WORD_RE = re.compile(r"[\w\u0900-\u0963]+")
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
    r"(?:it|this|that|them|these|those|both)(?: again| simply| briefly| please|"
    r" (?:to|in|into) (?:simple |easy |plain )?\w+(?: words| terms)?)*",
    r"(?:iska|iski|iske|isko|uska|uski|uske|usko|unka)(?: \w+){0,4} "
    r"(?:do|dijiye|batao|bataiye|samjhao|dikhao|sunao|karo)",
    r"(?:iska|iski|uska|uski)(?: kya)? matlab(?: kya)?(?: hai| hota hai)?",
    r"(?:इसका|इसकी|इसके|इसको|उसका|उसकी|उसके|उसको|उनका)(?: \S+){0,4} "
    r"(?:दो|दीजिए|बताओ|बताइए|समझाओ|दिखाओ|सुनाओ|करो)",
    r"(?:इसका|इसकी|उसका|उसकी)(?: क्या)? मतलब(?: क्या)?(?: है| होता है)?",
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
_CUT_OFF_RE = re.compile(r"(?:\.{3}|…|-)\s*$")
_CONNECTING = _words(
    "and or but because if the an than aur ya lekin kyunki agar और या लेकिन क्योंकि अगर कि"
)
_MEANS = frozenset(("matlab", "मतलब"))
_ASKS_MEANING = _words(
    "kya iska iski uska uski ka क्या इसका इसकी उसका उसकी का"
)  # "Iska kya matlab" is a whole question, "matlab" alone goes on.
_BEFORE_KI = _words(
    "bola boli bole bolo kaha kahi socha sochti sochta lagta laga pata hai tha suna matlab"
)  # "Usne bola ki" goes on, "Rahul ki" does not.


def understand(text: str) -> Understood:
    """Classify one message. The words themselves are never changed or logged."""
    core = _CALL_RE.sub("", text.strip())
    bare = core.strip(" \t\n.!?,।…").strip()
    if _RESET.fullmatch(bare):
        return Understood(Intent.RESET)
    if _RECALL.fullmatch(bare):
        return Understood(Intent.RECALL)
    if _IDENTITY.fullmatch(bare):
        return Understood(Intent.IDENTITY)
    if _MODEL.fullmatch(bare):
        return Understood(Intent.MODEL)
    if polite := _REMEMBER_POLITELY.fullmatch(bare):
        return Understood(Intent.REMEMBER, polite["what"].strip(" ,:"))
    if not core.rstrip().endswith("?"):
        if _REMEMBER_THIS.fullmatch(bare):
            return Understood(Intent.REMEMBER)
        for pattern in _REMEMBER:
            found = pattern.fullmatch(bare)
            if found and not _NOT_A_FACT_RE.match(found["what"]):
                return Understood(Intent.REMEMBER, found["what"].strip(" ,:"))
        for pattern in _FORGET:
            found = pattern.fullmatch(bare)
            if found and not _NOT_A_NOTE_RE.match(found["what"].strip()):
                return Understood(Intent.FORGET, found["what"].strip(" ,:"))
    if _LEANING.fullmatch(bare):
        return Understood(Intent.FOLLOW_UP, needs_context=True)
    if _POINTER_RE.search(bare) and len(bare.split()) <= 12:
        return Understood(Intent.FOLLOW_UP)
    return Understood(Intent.TALK)


def confirmation(text: str) -> str:
    """Read an answer to a yes-or-no question: `yes`, `no`, `unclear`, or `` for other talk."""
    words = _WORD_RE.findall(_CALL_RE.sub("", text.strip()).lower().replace("'", ""))
    while words and words[-1] in ("sam", "samriddhi"):
        words.pop()
    if not words or words == ["ha"] * len(words) and len(words) > 1:  # Laughing.
        return ""
    plain = all(word in _YES_WORDS or word in _BESIDE_WORDS for word in words)
    if plain and (words[0] in _YES_WORDS or words[:2] == ["of", "course"]):
        return "yes"
    if _YES_ALONE.fullmatch(" ".join(words)):
        return "yes"
    if words[0] in _NO_WORDS:
        allowed = _NO_WORDS | _YES_WORDS | _BESIDE_WORDS
        return "no" if all(word in allowed for word in words) else ""
    return "unclear" if words[0] in _YES_WORDS and len(words) <= 6 else ""


_MIC = r"(?:mic|mike|maik|mick|microphone)"
_MIC_HINDI = r"(?:माइक|माईक|माइक्रोफ़ोन|माइक्रोफोन)"
_MAKE = r"kar(?:o| ?do| ?dijiye| ?dena|na)"
_MAKE_HINDI = r"(?:करो|कर दो|कर दीजिए|कर देना|करना)"
_MIC_OFF = _exact(
    rf"(?:(?:turn|switch|shut) off|close|mute|disable) (?:the |your |my )?{_MIC}",
    rf"(?:turn|switch|shut) (?:the |your |my )?{_MIC} off",
    rf"(?:the |your |my |apna )?{_MIC} (?:ko )?(?:off|(?:off|of|band|bandh|mute|close) {_MAKE})",
    rf"mute(?: {_MAKE})?",
    r"(?:stop listening|don'?t listen|do not listen)(?: to me)?",
    rf"(?:mujhe |meri baat )?(?:sunna band {_MAKE}|mat suno)",
    rf"(?:अपना )?{_MIC_HINDI} (?:को )?(?:ऑफ़|ऑफ|(?:ऑफ़|ऑफ|बंद|म्यूट) {_MAKE_HINDI})",
    rf"म्यूट(?: {_MAKE_HINDI})?",
    rf"(?:मुझे |मेरी बात )?(?:सुनना बंद {_MAKE_HINDI}|मत सुनो)",
)
_PAUSE = _exact(
    # Speech recognition also writes "chup" as "chop".
    r"(?:bilkul )?(?:chup|choop|chop)(?: (?:chup|choop|chop))*"
    r"(?: (?:ho ja(?:o|iye)?|raho|karo|baitho))?",
    r"(?:be |keep |stay )?(?:quiet|silent)|silence|shh+|shut up",
    r"stop(?: it| talking| speaking)?",
    rf"(?:khamosh|shant) (?:ho jao|raho)|khamosh|bolna band {_MAKE}|mat bolo",
    r"(?:बिल्कुल )?चुप(?: चुप)*(?: (?:हो जा|हो जाओ|हो जाइए|रहो|करो|बैठो))?",
    rf"(?:ख़ामोश|खामोश|शांत) (?:हो जाओ|रहो)|ख़ामोश|खामोश|बोलना बंद {_MAKE_HINDI}|मत बोलो",
)
_BESIDE_QUIET = (
    r"(?:okay|ok|please|pls|now|just|sam|samriddhi|accha|achha|acha|bas|ab|abhi|theek hai|"
    r"thik hai|zara|jara|yaar|arey|arre|अच्छा|बस|अब|अभी|ठीक है|ज़रा|जरा|यार|अरे|प्लीज़|प्लीज|सैम|"
    r"समृद्धि)"
)
_ONLY_BESIDE_RE = re.compile(rf"{_BESIDE_QUIET}(?:\s+{_BESIDE_QUIET})*", re.I)
_BEFORE_QUIET_RE = re.compile(rf"^(?:{_BESIDE_QUIET}\s+)+", re.I)
_AFTER_QUIET_RE = re.compile(rf"(?:\s+{_BESIDE_QUIET})+$", re.I)


class Quiet(Enum):
    MIC_OFF = "mic_off"  # Close the microphone.
    PAUSE = "pause"  # Stop talking, and wait to be called.


def wants_quiet(text: str) -> Quiet | None:
    """What a message asks for, also when said twice.

    "Mic off" between commas or full stops counts even if other talk was picked up around it:
    closing the microphone by mistake costs one key, leaving it open may cost privacy. "Be
    quiet" must stand alone.
    """
    wanted: Quiet | None = None
    other = False
    for part in re.split(r"[.,!?…।]+", _CALL_RE.sub("", text.strip())):
        part = " ".join(part.split())
        if not part or _ONLY_BESIDE_RE.fullmatch(part):
            continue
        part = _AFTER_QUIET_RE.sub("", _BEFORE_QUIET_RE.sub("", part))
        if _MIC_OFF.fullmatch(part):
            return Quiet.MIC_OFF
        if _PAUSE.fullmatch(part):
            wanted = Quiet.PAUSE
        else:
            other = True
    return None if other else wanted


def is_unfinished(text: str) -> bool:
    """True if speech seems to stop in the middle, as in "Explain Python and"."""
    text = text.strip()
    if text.endswith("?"):
        return False
    words = [word.lower() for word in _WORD_RE.findall(text)]
    if not words:
        return False
    last, before = words[-1], words[-2] if len(words) > 1 else ""
    return bool(
        _CUT_OFF_RE.search(text)
        or last in _CONNECTING
        or (last in _MEANS and before not in _ASKS_MEANING)
        or (last == "ki" and before in _BEFORE_KI)
        or (last == "that" and before == "so")
    )
