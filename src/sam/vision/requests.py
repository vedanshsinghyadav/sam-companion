"""Find a request to look at something in the user's own words, by fixed rules.

Only the user's message is read here. A text on the screen, in a picture, or from a model never is.
"""

from __future__ import annotations

import re

from sam.pc_control.policy import Policy
from sam.pc_control.requests import Request, core_of

_SCREEN = r"(?:screen|window|display|monitor)"
_THE = r"(?:my |the |this |that |current )"
# After the request itself, more may follow: "look at my screen and tell me what to do".
_MORE = r"(?:[\s,.;:!?-]+.*)?"
_LOOK = re.compile(
    rf"(?:take a look at|look at|see|read|check|describe|summari[sz]e|explain|analy[sz]e) "
    rf"{_THE}{_SCREEN}{_MORE}|"
    rf"what(?:'s| is| do you see| can you see| does it say)(?: there| written| shown| open)? on "
    rf"{_THE}{_SCREEN}{_MORE}|"
    rf"what does {_THE}{_SCREEN} (?:say|show){_MORE}|"
    rf"(?:can you |do you )?see {_THE}{_SCREEN}|"
    rf"(?:take|make) a screenshot{_MORE}|"
    rf"(?:meri |mera |mere |is |iss |yeh |ye )?{_SCREEN} (?:ko )?"
    rf"(?:dekho|dekh ?lo|dekh ?kar|dekhke|dekh ?ke|padho|padh ?do|check kar(?:o| ?do)?){_MORE}|"
    rf"(?:meri |mera |mere |is |iss )?{_SCREEN} (?:pe|par|pr|mein|me) (?:abhi )?kya "
    rf"(?:hai|likha hai|dikh rah[ai] hai|chal rah[ai] hai|khula hai){_MORE}|"
    rf"(?:मेरी |मेरा |मेरे |इस |यह |ये )?(?:स्क्रीन|विंडो|विन्डो) (?:को )?"
    rf"(?:देखो|देख लो|देखकर|देख कर|देखके|पढ़ो|पढ़ो|पढ़ दो|चेक करो|चेक कर दो){_MORE}|"
    rf"(?:मेरी |मेरा |इस )?(?:स्क्रीन|विंडो|विन्डो) (?:पर|पे|में) (?:अभी )?क्या "
    rf"(?:है|लिखा है|दिख रहा है|चल रहा है|खुला है){_MORE}",
    re.I | re.S,
)
_WRONG = r"(?:error|warning|problem|message|popup|pop-up|dialog)(?: message)?"
_TROUBLE = re.compile(
    rf"what(?:'s| is| does| do) (?:this|that|the) {_WRONG}(?: mean| say| about| here)?"
    rf"(?: on {_THE}?{_SCREEN})?|"
    rf"(?:fix|solve|explain|read|check|look at|see|help(?: me)? with|troubleshoot) "
    rf"(?:this|that|the) {_WRONG}(?: here| for me| on {_THE}?{_SCREEN})?|"
    rf"why (?:am i getting|do i get|am i seeing|do i see|is there) (?:this|that|an?) {_WRONG}|"
    rf"what(?:'s| is| went) wrong (?:here|on {_THE}?{_SCREEN})|"
    rf"(?:yeh|ye|yah|is|iss) {_WRONG} (?:kya hai|ka (?:kya )?matlab(?: kya)?(?: hai)?|"
    rf"kyun? (?:aa? ?rah[ai] hai|hai)|ko (?:theek|fix) kar(?:o| ?do)|dekho|padho|samjhao)|"
    rf"(?:यह|ये|इस) (?:एरर|त्रुटि|गलती|समस्या|वॉर्निंग) (?:क्या है|का (?:क्या )?मतलब(?: क्या)?(?: है)?|"
    rf"क्यों (?:आ रहा है|आ रही है|है)|को ठीक करो|देखो|पढ़ो|पढ़ो|समझाओ)",
    re.I,
)
_PARTS = re.compile(
    rf"what (?:can|could|should) i (?:click|press)(?: on)?(?: here| now| in {_THE}{_SCREEN}| on "
    rf"{_THE}{_SCREEN})?|(?:which|what) buttons (?:are|do you see|can you see)"
    rf"(?: there| here| in {_THE}{_SCREEN}| on {_THE}{_SCREEN})?|"
    rf"(?:list|show(?: me)?) (?:the |all |all the )?buttons|"
    rf"(?:yahan |yaha )?(?:kaun ?se|kaun ?kaun ?se) buttons? (?:hai|hain)|"
    rf"(?:यहाँ |यहां )?कौन ?से बटन (?:है|हैं)",
    re.I,
)
_PRESS = (
    re.compile(r"(?:press|click)(?: on)? (?:the )?(?P<x>.+?)(?P<b> button)?", re.I),
    re.compile(r"(?P<x>.+?)(?P<b> button)? (?:ko )?(?:dabao|daba ?do|press kar(?:o| ?do)|"
               r"(?:pe |par )?click kar(?:o| ?do))", re.I),
    re.compile(r"(?P<x>.+?)(?P<b> बटन)? (?:को )?(?:दबाओ|दबा दो|प्रेस करो|(?:पर |पे )?क्लिक करो)"),
)  # fmt: skip
_PICTURE = r"(?:picture|photo|image|screenshot|pic)"
_COPIED = re.compile(
    rf"(?:look at|see|read|check|describe|explain|what(?:'s| is) (?:in|on)) (?:the |my |this )?"
    rf"(?:copied {_PICTURE}|clipboard|{_PICTURE} (?:that )?(?:i|I)(?:'ve| have)? (?:just )?copied|"
    rf"{_PICTURE} (?:in|on|from) (?:the |my )?clipboard){_MORE}|"
    rf"(?:maine jo )?(?:copied|copy ki hui|copy kiya hua) {_PICTURE} (?:ko )?"
    rf"(?:dekho|padho){_MORE}|"
    rf"(?:कॉपी की हुई|कॉपी किया हुआ) (?:तस्वीर|फोटो|फ़ोटो) (?:को )?(?:देखो|पढ़ो|पढ़ो){_MORE}",
    re.I | re.S,
)
_AGAIN = re.compile(
    rf"\b(?:in|on|about|from) (?:the|that|this) (?:last )?{_PICTURE}\b|"
    rf"\b(?:describe|explain|summari[sz]e|read) (?:the|that|this) {_PICTURE}\b|"
    rf"\b(?:{_PICTURE}|tasveer|tasvir) (?:me|mein|ke baare)\b|(?:तस्वीर|फोटो|फ़ोटो) (?:में|के बारे)",
    re.I,
)
# SAM does not recognize people, and does not judge how they feel or what they are.
_PERSON = re.compile(
    r"\bwho(?:'s| is| are| was)\b|\brecogni[sz]e (?:him|her|them|this (?:man|woman|person|face))|"
    r"\bwhose face\b|\bhow old\b|\b(?:what|which) (?:race|religion|caste|ethnicity|gender)\b|"
    r"\b(?:is|are|does|do|how) (?:he|she|they|this (?:man|woman|person|girl|boy))\b.*\b(?:feel\w*|"
    r"sad|happy|angry|lying|attractive|pretty|ugly|gay|muslim|hindu|christian|sick|drunk)\b|"
    r"\bkaun (?:hai|hain|he)\b|कौन (?:है|हैं)",
    re.I,
)
_SHOWN = re.compile(r"\b(?:this|that|he|she|him|her|they|yeh|ye|yah|woh)\b|यह|ये|वह|वो", re.I)
_FORGET = re.compile(
    rf"(?:forget|delete|discard|drop|throw away|erase) (?:the|that|this|my|all) (?:last )?"
    rf"(?:{_PICTURE}s?|what you (?:just )?saw)|forget what you (?:just )?saw|"
    rf"(?:yeh |ye |is |woh )?(?:{_PICTURE}|tasveer) (?:ko )?"
    rf"(?:bhool jao|hata ?do|delete kar(?:o| ?do))|"
    rf"(?:यह |इस |वह )?(?:तस्वीर|फोटो|फ़ोटो|स्क्रीनशॉट) (?:को )?"
    rf"(?:भूल जाओ|हटा दो|डिलीट करो|डिलीट कर दो)",
    re.I,
)
_CAMERA = re.compile(
    r"(?:take|click|capture|shoot) (?:a |one |my )?(?:photo|picture|pic|selfie)"
    r"(?: of me)?(?: (?:with|from|using) (?:the |my )?(?:camera|webcam))?|"
    r"(?:use|look through|see through|look with) (?:the |my )?(?:camera|webcam)|"
    r"(?:camera se |webcam se )?(?:meri )?(?:ek )?(?:photo|picture|selfie) "
    r"(?:lo|le ?lo|khicho|kheencho|khinch ?lo)|camera se dekho|"
    r"(?:कैमरे से |कैमरा से )?(?:मेरी )?(?:एक )?(?:फोटो|फ़ोटो|तस्वीर|सेल्फी) (?:लो|ले लो|खींचो|खींच लो)|"
    r"कैमरे से देखो",
    re.I,
)


def understand_look(text: str, policy: Policy, *, saw_something: bool) -> Request | None:
    """Return what to look at, or None if this is not about seeing.

    "Look at my screen" is always answered, so that nobody believes a model that only pretends.
    A phrase that could be normal talk counts only if the user gave the permission for it.
    """
    core = core_of(text)
    if not core or len(core) > 400:
        return None
    sees = policy.enabled and "screen" in policy.permissions
    if saw_something:
        if _FORGET.fullmatch(core):
            return Request("forget_look")
        if _PERSON.search(core) and (_AGAIN.search(core) or _SHOWN.search(core)):
            return Request("person")
    if _CAMERA.fullmatch(core):
        return Request("camera")
    if _COPIED.fullmatch(core):
        return Request("copied")
    if _LOOK.fullmatch(core):
        return Request("trouble" if re.search(r"\berrors?\b|एरर|त्रुटि", core, re.I) else "look")
    if saw_something and _AGAIN.search(core):
        return Request("again")
    if sees and _TROUBLE.fullmatch(core):
        return Request("trouble")
    if sees and _PARTS.fullmatch(core):
        return Request("parts")
    may_press = policy.enabled and "input" in policy.permissions
    for pattern in _PRESS if len(core) <= 80 else ():
        if (match := pattern.fullmatch(core)) and (may_press or (sees and match["b"])):
            return Request("press", match["x"].strip(" \"'“”‘’"))
    return None
