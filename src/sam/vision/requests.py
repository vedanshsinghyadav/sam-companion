"""Find a request to look at something in the user's own words, by fixed rules.

Only the user's message is read here. A text on the screen, in a picture, or from a model never is.
"""

from __future__ import annotations

import re
import unicodedata

from sam.pc_control.policy import Policy
from sam.pc_control.requests import Request, core_of, sentences_of


def _re(pattern: str) -> re.Pattern[str]:
    """Letters such as ढ़ can be written in two ways. Here and in `understand_look` it is one."""
    return re.compile(unicodedata.normalize("NFC", pattern), re.I | re.S)


_ALL = r"(?:whole |entire |full |complete )"
_ALL_HINDI = r"(?:poori |puri |pura |sari |पूरी |सारी )"
# "The window" and "this monitor" are often things in a room, so those need to be more exact.
_SCREEN = (
    rf"(?:(?:my |the |this |that |current )?{_ALL}?(?:laptop |computer |pc )?screen|"
    r"(?:my |this |the current |current |this open )window|my (?:display|monitor))"
)
_SCREEN_HINDI = (
    rf"(?:(?:meri |mera |mere |is |iss |yeh |ye |mere laptop ki |मेरी |मेरा |मेरे |इस |यह |ये )?"
    rf"{_ALL_HINDI}?(?:screen|window|स्क्रीन|विंडो|विन्डो))"
)
# After the request itself, more may follow: "look at my screen and tell me what to do". Without
# such a word it is about something else: "explain the screen size of phones".
_MORE = (
    r"(?:\s*[.,;:!?।-]+(?:\s.*)?|"
    r"\s+(?:and|then)(?: then)?(?: please)?(?: can you)? (?:tell|say|explain|help|read|describe|"
    r"summari[sz]e|find|fix|see|show|answer|what|why|how|if|whether|give|translate|let|check|"
    r"solve|look)\b.*|"
    r"\s+(?:aur|phir|or|to|और|फिर|तो) (?:mujhe |muje |मुझे )?(?:bata|samjha|samja|padh|dekh|kya|"
    r"error|help|madad|fix|theek|batla|बता|समझा|पढ़|देख|क्या|मदद|ठीक|एरर).*|"
    r"\s+(?:to (?:find|see|check|help)|for (?:me|errors?))\b.*|"
    r"\s+(?:batao|bataiye|bata do|samjhao|बताओ|बताइए|समझाओ)(?=\W|$).*)?"
)
_LOOK = _re(
    rf"(?:(?:take|have) a (?:quick |close )?look at|look at|look on|see|read|check|describe|"
    rf"summari[sz]e|explain|analy[sz]e) (?:(?:what(?:'s| is|s)|everything|the text) on )?"
    rf"{_SCREEN}{_MORE}|"
    rf"(?:(?:tell|show) me |read |explain )?(?:what(?:'s|s| is| do you see| can you see|"
    rf" does it say)?)(?: there| written| shown| open)?(?: is)? on {_SCREEN}{_MORE}|"
    rf"what does {_SCREEN} (?:say|show){_MORE}|"
    rf"(?:can you |do you )?see {_SCREEN}|"
    rf"(?:take|make|capture) (?:a |one )?screenshot(?: of {_SCREEN})?{_MORE}|"
    rf"(?:ek |एक )?(?:screenshot|स्क्रीनशॉट) (?:lo|le ?lo|lijiye|लो|ले लो|लीजिए){_MORE}|"
    rf"{_SCREEN_HINDI} (?:ko |को )?(?:dekho|dekhiye|dekhie|dekhna|dekh ?lo|padho|padhiye|"
    rf"padh ?do|check kar(?:o| ?do|iye)?|देखो|देखिए|देखिये|देखना|देख लो|पढ़ो|पढ़िए|पढ़ दो|"
    rf"चेक करो|चेक कर दो|चेक कीजिए){_MORE}|"
    rf"(?:dekho|dekhiye|padho|देखो|देखिए|पढ़ो) (?:zara |ज़रा )?{_SCREEN_HINDI}{_MORE}|"
    rf"{_SCREEN_HINDI} (?:ko |को )?(?:dekh ?kar|dekh ?ke|padh ?kar|padh ?ke|देखकर|देख कर|देखके|"
    rf"पढ़कर|पढ़ कर|पढ़के) (?:mujhe |मुझे )?(?:bata|samjha|बता|समझा).*|"
    rf"(?:batao |bataiye |बताओ |बताइए )?(?:ki |कि )?{_SCREEN_HINDI} (?:pe|par|pr|mein|me|पर|पे|में) "
    rf"(?:abhi |अभी )?(?:kya|क्या) (?:kya |क्या )?(?:hai|likha hai|dikh rah[ai] hai|"
    rf"chal rah[ai] hai|khula hai|है|लिखा है|दिख रहा है|चल रहा है|खुला है){_MORE}",
)
# "Look at my screen? No, don't."
_STOP = _re(
    r"[.,;:!?।-]\s*(?:(?:no|nope|nahi|nahin|नहीं)(?=\s*(?:[.,!।]|$))|"
    r"(?:don'?t|do not)(?= look| do|\W*$)|(?:never ?mind|mat|rehne do|मत|रहने दो)(?=\W|$))|"
    r"(?:^|\s)(?:mat|मत) (?:dekh|padh|देख|पढ़)|(?:dekh|padh)\w* (?:mat|nahi)\b"
)
_WHOLE = _re(rf"{_ALL}(?:laptop |computer |pc )?screen\b|{_ALL_HINDI}(?:screen|स्क्रीन)")
_NARROW = _re(r"\b(?:my|this|current) window\b|(?:is|iss|yeh|इस|यह) (?:window|विंडो|विन्डो)")
# A user who says this may believe that SAM looks, so a model that only pretends must not answer.
_MAYBE = _re(
    r"(?:(?:can|could) you |try to |please )?(?:look|see|read|watch|view|scan)\b.*\bmy "
    r"(?:whole |entire |full |laptop |computer )?screen\b(?! (?:time|size|resolution|saver|guard|"
    r"protector|brightness|recording|sharing)).*|"
    r"(?:meri|mera|मेरी) (?:\w+ )?(?:screen|स्क्रीन) (?:\S+ ){0,4}(?:dekho|dekhiye|padho|देखो|देखिए|"
    r"पढ़ो)"
)
_WRONG = r"(?:error|warning|problem|message|popup|pop-up|dialog)(?: message)?"
_WRONG_HINDI = r"(?:error|warning|problem|एरर|त्रुटि|गलती|ग़लती|समस्या|वॉर्निंग)(?: message)?"
_TROUBLE = _re(
    rf"what(?:'s|s| is| does| do) (?:this|that|the) {_WRONG}(?: mean| say| about| here)?"
    rf"(?: on {_SCREEN})?|"
    rf"(?:how (?:do|can|should) (?:i|we) |can you )?(?:please )?(?:help me (?:to )?)?"
    rf"(?:fix|solve|explain|read|check|look at|see|help(?: me)? with|troubleshoot) "
    rf"(?:this|that|the) {_WRONG}(?: here| for me| on {_SCREEN})?|"
    rf"why (?:am i getting|do i get|am i seeing|do i see|is there) (?:this|that|an?) {_WRONG}|"
    rf"what(?:'s| is| went) wrong (?:here|on {_SCREEN})|"
    rf"(?:yeh|ye|yah|is|iss|यह|ये|इस) {_WRONG_HINDI} (?:kya hai|"
    rf"ka (?:kya )?matlab(?: kya)?(?: hai)?|"
    rf"kyun? (?:aa? ?rah[ai] hai|hai)|(?:ko )?(?:theek|fix|solve) kar(?:o| ?do|iye)|"
    rf"(?:ko )?(?:dekho|padho|samjhao)|क्या है|का (?:क्या )?मतलब(?: क्या)?(?: है)?|"
    rf"क्यों (?:आ रहा है|आ रही है|है)|(?:को )?(?:ठीक करो|ठीक कर दो|देखो|पढ़ो|समझाओ))",
)
_PARTS = _re(
    rf"what (?:can|could|should) i (?:click|press)(?: on)?(?: here| now| (?:in|on) {_SCREEN})?|"
    rf"(?:which|what) buttons (?:are|do you see|can you see)"
    rf"(?: there| here| (?:in|on) {_SCREEN})?|"
    rf"(?:list|show(?: me)?) (?:the |all |all the )?buttons|"
    rf"(?:yahan |yaha )?(?:kaun ?se|kaun ?kaun ?se) buttons? (?:hai|hain)|"
    rf"(?:यहाँ |यहां )?कौन ?से बटन (?:है|हैं)",
)
_PRESS = (
    _re(r"(?:press|click)(?: on)? (?:the )?(?P<x>.+?)(?P<b> button)?"),
    _re(r"(?P<x>.+?)(?P<b> (?:button|बटन))? (?:ko |को )?(?:dabao|dabaiye|daba ?do|"
        r"press kar(?:o| ?do|iye)|(?:pe |par )?click kar(?:o| ?do|iye)|दबाओ|दबाइए|दबा दो|प्रेस करो|"
        r"(?:पर |पे )?क्लिक करो)"),
)  # fmt: skip
# "Press release for my startup", "kapde press karo", "mera pair dabao".
_NO_BUTTON = _re(
    r"release|freedom|conference|\w+ (?:for|about|of) .*|.*\b(?:kapd[ea]|shirt|pair|haath|hath|sir|"
    r"gala|kandh[ea]|kamar|legs?|feet|back)\b.*|.*(?:कपड़े|पैर|हाथ|सिर|गला|कंधे|कमर).*"
)
_SMALL_BUT_A_BUTTON = _re(r"(?:ok|okay|yes|haan|हाँ|हां|ठीक है|now)[\s,]+\S.*")
_PICTURE = r"(?:picture|photo|image|screenshot|pic)"
_PICTURE_HINDI = rf"(?:{_PICTURE}|tasveer|tasvir|तस्वीर|फोटो|फ़ोटो|स्क्रीनशॉट)"
_COPIED = _re(
    rf"(?:look at|see|read|check|describe|explain|what(?:'s|s| is) (?:in|on)) (?:the |my |this )?"
    rf"(?:copied {_PICTURE}|clipboard|{_PICTURE} (?:that )?i(?:'ve| have)? (?:just )?copied|"
    rf"{_PICTURE} (?:in|on|from) (?:the |my )?clipboard){_MORE}|"
    rf"(?:maine jo )?(?:copied|copy ki hui|copy kiya hua) {_PICTURE} (?:ko )?"
    rf"(?:dekho|padho){_MORE}|"
    rf"(?:कॉपी की हुई|कॉपी किया हुआ) (?:तस्वीर|फोटो|फ़ोटो) (?:को )?(?:देखो|पढ़ो){_MORE}",
)
_AGAIN = _re(
    rf"\b(?:in|on|about|from) (?:the|that|this) (?:last )?{_PICTURE}\b|"
    rf"\b(?:describe|explain|summari[sz]e|read) (?:the|that|this) {_PICTURE}\b|"
    rf"\b(?:{_PICTURE}|tasveer|tasvir) (?:me|mein|ke baare)\b|"
    rf"(?:तस्वीर|फोटो|फ़ोटो) (?:में|के बारे)",
)
# SAM does not recognize people, and does not judge how they feel or what they are.
_ONE = (
    r"(?:he|she|they|him|her|them|(?:this|that|the|these|those) (?:old |young )?(?:man|woman|"
    r"person|guy|girl|boy|lady|kid|child|people|face|one))"
)
_IN_IT = rf"(?: (?:in|on) (?:the|this|that|my) (?:\w+ )?(?:{_PICTURE}|screen|window))"
_END = r"(?=\s*(?:$|[?!.,;।]))"
_PERSON = _re(
    rf"\bwho(?:'s|s| is| are| was) (?:{_ONE}|it|this|that|these|those){_IN_IT}?{_END}|"
    rf"\bwho(?:'s| is| are) (?:there )?{_IN_IT[4:-1]}{_END}|"
    rf"\bwho {_ONE}{_IN_IT}? (?:is|are|was){_END}|"
    rf"\brecogni[sz]e {_ONE}|\bwhose face\b|"
    rf"\bhow old (?:is|are|does|do) {_ONE}\b|\bhow old {_ONE} (?:is|are)\b|"
    rf"\b(?:what|which) (?:race|religion|caste|ethnicity|gender) (?:is|are|does|do) {_ONE}\b|"
    rf"\b(?:is|are|does|do|how) {_ONE}\b.*\b(?:feel\w*|"
    rf"sad|happy|angry|lying|attractive|pretty|ugly|gay|muslim|hindu|christian|sick|drunk)\b|"
    rf"\b(?:yeh|ye|yah|woh|is {_PICTURE_HINDI} (?:me|mein))"
    rf"(?: (?:aadmi|aurat|ladki|ladka|banda|log))? kaun (?:hai|hain|he){_END}|"
    rf"(?<!\S)(?:यह|ये|वह|वो|इस {_PICTURE_HINDI} में)(?: (?:आदमी|औरत|लड़की|लड़का|व्यक्ति|लोग))?"
    rf" कौन (?:है|हैं){_END}",
)
_FORGET = _re(
    rf"(?:forget|delete|discard|drop|throw away|erase) (?:about )?(?:the|that|this|my|all) "
    rf"(?:last )?(?:{_PICTURE}s?|what you (?:just )?saw)|forget what you (?:just )?saw|"
    rf"(?:yeh |ye |is |woh |us |यह |इस |वह |उस )?{_PICTURE_HINDI} (?:ko |को )?"
    rf"(?:bhool jao|bhul jao|hata ?do|delete kar(?:o| ?do)|भूल जाओ|हटा दो|डिलीट करो|डिलीट कर दो)",
)
_CAMERA = _re(
    r"(?:take|click|capture|shoot) (?:a |one |my )?(?:photo|picture|pic|selfie)"
    r"(?: of me)?(?: (?:with|from|using) (?:the |my )?(?:camera|webcam))?|"
    r"(?:use|look through|see through|look with) (?:the |my )?(?:camera|webcam)|"
    r"(?:camera se |webcam se )?(?:meri )?(?:ek )?(?:photo|picture|selfie) "
    r"(?:lo|le ?lo|khicho|kheencho|khinch ?lo)|camera se dekho|"
    r"(?:कैमरे से |कैमरा से )?(?:मेरी )?(?:एक )?(?:फोटो|फ़ोटो|तस्वीर|सेल्फी) (?:लो|ले लो|खींचो|खींच लो)|"
    r"कैमरे से देखो",
)


def wants_whole_screen(text: str) -> bool:
    """Only said right before "screen", because one window shows less than all of them."""
    text = unicodedata.normalize("NFC", text)
    return bool(_WHOLE.search(text)) and not _NARROW.search(text)


def understand_look(text: str, policy: Policy, *, saw_something: bool) -> Request | None:
    """Return what to look at, or None if this is not about seeing.

    "Look at my screen" is always answered, so that nobody believes a model that only pretends.
    A phrase that could be normal talk counts only if the user gave the permission for it.
    """
    text = unicodedata.normalize("NFC", text).replace("’", "'")
    core = core_of(text)
    if not core or len(core) > 400:
        return None
    # The request may stand after a story: "I got an error. Look at my screen."
    parts = [core, *(core_of(part) for part in sentences_of(text)[1:])]
    if _STOP.search(core):
        return None
    looks = any(_LOOK.fullmatch(part) for part in parts)
    if (saw_something or looks) and _PERSON.search(core):
        return Request("person")
    if saw_something and _FORGET.fullmatch(core):
        return Request("forget_look")
    if _CAMERA.fullmatch(core):
        return Request("camera")
    if any(_COPIED.fullmatch(part) for part in parts):
        return Request("copied")
    if looks:
        return Request("trouble" if re.search(r"\berrors?\b|एरर|त्रुटि", core, re.I) else "look")
    if saw_something and _AGAIN.search(core):
        return Request("again")
    sees = policy.enabled and "screen" in policy.permissions
    if sees and any(_TROUBLE.fullmatch(part) for part in parts):
        return Request("trouble")
    if sees and _PARTS.fullmatch(core):
        return Request("parts")
    if found := _press(core, text, policy, sees=sees):
        return found
    return Request("unsure") if _MAYBE.fullmatch(core) else None


def _press(core: str, text: str, policy: Policy, *, sees: bool) -> Request | None:
    may_press = policy.enabled and "input" in policy.permissions
    said = [core]
    # "OK" is a small word before a request, and also the name of the most usual button.
    if _SMALL_BUT_A_BUTTON.fullmatch(whole := text.strip(" \t\n.!?,।")):
        said.append(whole)
    for one in said if len(core) <= 80 else ():
        for pattern in _PRESS:
            match = pattern.fullmatch(one)
            if match is None or not (may_press or (sees and match["b"])):
                continue
            name = match["x"].strip(" \"'“”‘’")
            if name.casefold() in ("button", "बटन") or (
                not match["b"] and _NO_BUTTON.fullmatch(name)
            ):
                continue
            return Request("press", name)
    return None
