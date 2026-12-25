"""Find a plain request for the PC in the user's own words, by fixed rules.

No language model takes part: what a model, a file, or a website says never becomes an action.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

# Small words before a request, in any order: "Theek hai. Sam, please open Notepad". No word
# that means no is here.
_LEAD = re.compile(
    r"(?:(?:hey|hi|hello|ok|okay|all ?right|yes|haan|theek hai|thik hai|accha|achha|acha|now|so|"
    r"and|ab|abhi|toh|chalo|yaar|arey|arre|sam|sham|samriddhi|"
    r"please|pls|plz|zara|jara|can you|could you|will you|would you|kya tum|kya aap|"
    r"हाँ|हां|ठीक है|अच्छा|अब|अभी|तो|चलो|यार|अरे|सैम|समृद्धि|"
    r"क्या तुम|क्या आप|ज़रा|जरा|प्लीज़|प्लीज)[\s,.!?:।]+)+",
    re.I,
)
_POLITE_END = re.compile(
    r"\s+(?:please|pls|plz|yaar|na|for me|right now|now|abhi|प्लीज़|प्लीज|यार|ना|अभी)\Z", re.I
)
_DO = r"kar(?:o| ?do| ?dijiye|na| ?dena| sakti ho| sakte ho)"
_DO_HINDI = r"(?:करो|कर दो|कर दीजिए|करना|कर देना|कर सकती हो)"
_OPEN = (
    re.compile(r"(?:open|launch|start)(?: up)? (?:the )?(?P<x>.+?)(?: app)?", re.I),
    re.compile(
        rf"(?P<x>.+?)(?: app)? (?:ko )?(?:k?hol(?:o| ?do)|khol(?:na| ?dena| ?dijiye)|kholiye|"
        rf"(?:open|start|chalu|launch) {_DO})", re.I,
    ),
    re.compile(rf"(?P<x>.+?)(?: ऐप)? (?:को )?(?:खोलो|खोल दो|खोलिए|खोलना|"
               rf"(?:ओपन|स्टार्ट|चालू) {_DO_HINDI})"),
)  # fmt: skip
_CLOSE = (
    re.compile(r"(?:close|clause|quit|exit) (?:the )?(?P<x>.+?)(?: app)?", re.I),
    re.compile(rf"(?P<x>.+?)(?: app)? (?:ko )?(?:band|close) {_DO}", re.I),
    re.compile(rf"(?P<x>.+?)(?: ऐप)? (?:को )?(?:बंद|क्लोज़|क्लोज) {_DO_HINDI}"),
)
_SWITCH = (
    re.compile(r"(?:switch|go) to (?:the )?(?P<x>.+?)(?: app| window)?", re.I),
    re.compile(rf"(?P<x>.+?) (?:pe|par|pr) (?:jao|switch {_DO})", re.I),
)
_PLACES = {
    "downloads": "downloads", "download": "downloads", "डाउनलोड्स": "downloads",
    "डाउनलोड": "downloads", "desktop": "desktop", "डेस्कटॉप": "desktop",
    "documents": "documents", "pictures": "pictures",
}  # fmt: skip
_PLACE = rf"(?P<x>{'|'.join(_PLACES)})(?: folder| फ़ोल्डर| फोल्डर)?"
_SORT = (
    re.compile(rf"(?:organi[sz]e|tidy(?: up)?|sort|clean up) (?:my |the )?{_PLACE}", re.I),
    re.compile(rf"(?:mera |mere |meri )?{_PLACE} (?:ko )?(?:organi[sz]e|sort|saaf|arrange|theek) "
               rf"{_DO}", re.I),
    re.compile(rf"(?:मेरा |मेरे )?{_PLACE} (?:को )?"
               rf"(?:साफ़|साफ|व्यवस्थित|ऑर्गेनाइज़|ऑर्गनाइज़|सॉर्ट) {_DO_HINDI}"),
)  # fmt: skip
_PC = r"(?:(?:my |the |this |mera |meri |mere )?(?:pc|computer|laptop|system))"
_PC_HINDI = r"(?:(?:मेरा |मेरे )?(?:पीसी|कंप्यूटर|कम्प्यूटर|लैपटॉप|सिस्टम))"
_HEALTH = re.compile(
    rf"why is {_PC}(?: so| running)? slow|check {_PC}(?:'s)?(?: health| performance)?|"
    rf"how is {_PC}(?: doing)?|"
    rf"{_PC} (?:itna |kyun |kyu )*slow (?:kyun |kyu )?(?:hai|chal raha hai)|"
    rf"{_PC} (?:check {_DO}|kaisa (?:hai|chal raha hai))|"
    rf"{_PC_HINDI} (?:इतना |क्यों )*(?:स्लो|धीमा) (?:क्यों )?(?:है|चल रहा है)|"
    rf"{_PC_HINDI} (?:चेक {_DO_HINDI}|कैसा (?:है|चल रहा है))|"
    r"(?:how much|what(?:'s| is) (?:my|the)|show(?: me)?(?: my| the)?|check(?: my| the)?) "
    r"(?:free )?(?:ram|memory|cpu|disk|storage|battery)(?: space| usage| level)?"
    r"(?: is (?:free|left|used))?|"
    r"(?:ram|cpu|disk|storage|battery|memory) kitn[aei] (?:hai|bachi hai|bacha hai|khali hai|"
    r"use ho rah[aei] hai)|(?:रैम|सीपीयू|डिस्क|स्टोरेज|बैटरी) कितन[ाीे] (?:है|बची है|खाली है)",
    re.I,
)
_UNDO = re.compile(
    rf"undo (?:that|it|this|the last (?:action|change|thing))|(?:yeh |ise |isko )?undo {_DO}|"
    rf"wapas pehle jaisa {_DO}|(?:इसे |इसको )?(?:अनडू|वापस पहले जैसा) {_DO_HINDI}",
    re.I,
)
_FLOW = re.compile(
    rf"(?:run|start|begin)(?: the| my)? (?P<x>.+?)(?: workflow)?|"
    rf"(?P<y>.+?)(?: workflow)? (?:shuru|start|chalu) {_DO}|"
    rf"(?P<z>.+?) (?:शुरू|स्टार्ट|चालू) {_DO_HINDI}",
    re.I,
)
_TURN_ON = re.compile(
    rf"(?:turn|switch) on (?:the |my )?pc(?: control)?|(?:turn|switch) (?:the |my )?pc control on|"
    rf"(?:enable|start) (?:the )?pc control|pc(?: control)? (?:ko )?on(?: {_DO})?|"
    rf"pc control (?:ko )?(?:chalu|start|enable) {_DO}|"
    rf"(?:पीसी|pc)(?: कंट्रोल)? (?:को )?(?:ऑन|चालू)(?: {_DO_HINDI})?",
    re.I,
)
# "pc band karo" means shutting the computer down, so turning off needs the word control.
_TURN_OFF = re.compile(
    rf"(?:turn|switch) off (?:the |my )?pc control|(?:turn|switch) (?:the |my )?pc control off|"
    rf"(?:disable|stop) (?:the )?pc control|pc control (?:ko )?(?:off|(?:off|band) {_DO})|"
    rf"(?:पीसी|pc) कंट्रोल (?:को )?(?:ऑफ़|ऑफ|बंद)(?: {_DO_HINDI})?",
    re.I,
)
_ALLOW = (
    # The command itself, said aloud: "SAM PC app add calculator". It still has to be typed.
    re.compile(r"(?:a )?(?:sam ?)?pc (?:app )?(?:add|ad|at) (?P<x>.+)", re.I),
    re.compile(r"(?:pc )?allows? (?:the |my )?(?P<x>.+?)", re.I),
    re.compile(rf"(?P<x>.+?) (?:ko )?allow(?: {_DO})?", re.I),
    re.compile(rf"(?P<x>.+?) (?:को )?(?:अलाउ|allow) {_DO_HINDI}"),
)
_AREAS = {
    "app": "apps", "apps": "apps", "applications": "apps", "ऐप": "apps", "ऐप्स": "apps",
    "file": "files", "files": "files", "फ़ाइल": "files", "फाइल": "files", "documents": "documents",
    "browser": "browser", "ब्राउज़र": "browser", "development": "development",
    "terminal": "terminal", "settings": "settings", "screen": "screen", "स्क्रीन": "screen",
    "camera access": "camera", "webcam": "camera", "phone": "phone", "smart home": "home",
}  # fmt: skip
# Said while PC control is off, these get an honest "it is off" and not a guess by a model.
WELL_KNOWN = frozenset(
    ("notepad", "calculator", "google chrome", "microsoft edge", "visual studio code", "word",
     "excel", "powerpoint", "spotify", "discord", "steam", "settings", "camera", "file explorer",
     "vlc media player", "command prompt", "windows powershell", "terminal", "task manager",
     "paint", "photos", "opera", "opera gx browser", "whatsapp", "telegram", "outlook", "onenote",
     "microsoft store", "youtube", "google", "gmail", "github", "wikipedia")
)  # fmt: skip
_KNOWN_SITES = {
    "youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com",
    "github": "github.com", "wikipedia": "wikipedia.org",
}  # fmt: skip


def allow_command(name: str) -> str:
    """What the user has to type to allow this app or website. SAM never does it herself."""
    if site := _KNOWN_SITES.get(name):
        return f"sam pc site add {site}"
    return f'sam pc app add "{name}"'


@dataclass(frozen=True, slots=True)
class Request:
    # open, close, switch, site, sort, health, undo, workflow, not_allowed, unknown, or permission.
    # The name of a permission is the command that the user has to type. Vision adds look, trouble,
    # parts, copied, again, person, forget_look, press, and camera; the smart home adds home.
    kind: str
    name: str = ""
    params: Mapping[str, str] = field(default_factory=dict)
    more: tuple[Request, ...] = ()  # Other apps to open after this one.


def _said(patterns: Iterable[re.Pattern[str]], text: str) -> str:
    for pattern in patterns:
        if found := pattern.fullmatch(text):
            return " ".join(found["x"].casefold().split())
    return ""


def match_app(name: str, apps: Iterable[str], aliases: Mapping[str, str]) -> str:
    """Return the one allowed app that is meant, or "". `apps` are lower-case names."""
    words = (aliases.get(name, name), name)
    known = sorted(apps)
    for wanted in words:
        if wanted in known:
            return wanted
    hits = [app for app in known if any(f" {wanted} " in f" {app} " for wanted in words)]
    return hits[0] if len(hits) == 1 else ""


def match_site(name: str, sites: Iterable[str]) -> str:
    """"youtube" and "youtube.com" both mean the allowed website youtube.com."""
    name = name.removeprefix("www.").removesuffix(" website").strip()
    for site in sites:
        if name == site or name == site.split(".")[-2 if "." in site else 0]:
            return site
    return ""


_OPEN_ONLY = (
    re.compile(r"(?:open|oper|launch),? (?P<x>\S+(?: \S+){0,4}?)(?: app)?", re.I),
    re.compile(rf"(?P<x>\S+(?: \S+){{0,4}}?)(?: app)? (?:ko )?"
               rf"(?:k?hol(?:o| ?do)|khol(?:na|un?)|open {_DO})", re.I),
    re.compile(rf"(?P<x>\S+(?: \S+){{0,4}}?)(?: ऐप)? (?:को )?"
               rf"(?:खोलो|खोल दो|खोलना|ओपन {_DO_HINDI})"),
)
# "Open your heart", "open the door", "open source", and "darwaza kholo" are not about apps.
_NO_APP_RE = re.compile(
    r"(?:^|\s)(?:the|a|an|my|your|his|her|our|their|it|this|that|them|up|to|and|or|for|in|about|with|"
    r"main|kya|mujhe|मैं|क्या|मुझे|source|mind|door|window|heart|eyes?|mouth|book|gate|ise|isko|usko|apna|apni|apne|mera|meri|mere|"
    r"aur|mat|nahi|kaise|kyun|darwaza|khidki|aankh|aankhen|dil|muh|kitaab|इसे|इसको|उसे|उसको|अपना|अपनी|"
    r"अपने|मेरा|मेरी|मेरे|और|मत|नहीं|कैसे|क्यों|दरवाज़ा|दरवाजा|खिड़की|आँख|आँखें|आंखें|दिल|मुँह|किताब)(?=\s|$)|"
    r"[.,!?;:।]\s",
    re.I,
)


def core_of(text: str) -> str:
    """The request without the small words around it."""
    match = _LEAD.match(text := text.strip())
    return _POLITE_END.sub("", text[match.end() if match else 0 :].strip(" \t\n.!?,।"))


def unknown_app(text: str, *, words: int = 3) -> str:
    """The name in a short "open X" that fits no app, or "". Ask only if nothing else fits."""
    name = _said(_OPEN_ONLY, core_of(text))
    return "" if len(name.split()) > words or len(name) > 40 or _NO_APP_RE.search(name) else name


_NEXT = re.compile(
    r"[,;]?\s+(?:and then|then|and|after that|aur phir|aur fir|aur|phir|fir|uske baad|और फिर|और|"
    r"फिर|उसके बाद)[\s,]+|[,;]\s+",
    re.I,
)
_OTHER_VERB = re.compile(
    r"(?:^|\s)(?:open|close|kholo|kholna|band|not|don'?t|never|खोलो|खोलना|बंद)(?=\s|$)", re.I
)
MAX_APPS = 6


def several_apps(text: str) -> tuple[str, ...]:
    """The names in "open Spotify, then camera" or "Spotify aur camera kholo", or ().

    Separate sentences each need their own "open", so that talk after a request is no name.
    """
    core = core_of(text)
    if len(core) > 200 or "\n" in core:
        return ()
    core = re.sub(r"^(open|oper|launch),\s+", r"\1 ", core, flags=re.I)
    sentences = [part for part in re.split(r"[.!?।]\s+", core) if part]
    names: list[str] = []
    for sentence in sentences:
        parts = [core_of(part) for part in _NEXT.split(sentence)]
        found = [_said(_OPEN_ONLY, part) for part in parts]
        if not (found[0] or found[-1]):
            return ()
        for part, name in zip(parts, found, strict=True):
            name = name or part.casefold().removeprefix("the ").removesuffix(" app")
            if not name or len(name) > 40 or len(name.split()) > 5:
                return ()
            if _NO_APP_RE.search(name) or _OTHER_VERB.search(name):
                return ()
            names.append(name)
    names = list(dict.fromkeys(names))
    return tuple(names) if 2 <= len(names) <= MAX_APPS else ()


def sentences_of(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?।])\s+", text.strip()) if part]


def request_among_talk(understand: Callable[[str], Request | None], text: str) -> Request | None:
    """Find the one sentence that asks for an app or website, as in "Close Opera. Thanks, bye."

    Only for small requests: SAM asks first, or the user chose that apps open without a question.
    """
    if len(text) > 300 or "\n" in text.strip():
        return None
    asking = ("open", "close", "switch", "site", "not_allowed")
    parts = [understand(part) for part in sentences_of(text)]
    found = {(r.kind, r.name): r for r in parts if r is not None and r.kind in asking}
    return next(iter(found.values())) if len(found) == 1 else None


def understand_request(
    text: str,
    *,
    apps: Iterable[str],
    sites: Iterable[str],
    workflows: Iterable[str],
    aliases: Mapping[str, str],
    any_app: bool = False,
) -> Request | None:
    """Return what the user asks for, or None if this is just talk.

    `any_app`: apps that are not in `apps` may be opened too.
    """
    core = core_of(text)
    if not core or len(core) > 120 or "\n" in core:
        return None
    if _TURN_ON.fullmatch(core):
        return Request("permission", "sam pc on")
    if _TURN_OFF.fullmatch(core):
        return Request("permission", "sam pc off")
    if wanted := _said(_ALLOW, core):
        if wanted in _AREAS:
            return Request("permission", f"sam pc allow {_AREAS[wanted]}")
        app = aliases.get(wanted, wanted)
        if app in WELL_KNOWN or match_app(wanted, apps, aliases):
            return Request("permission", allow_command(app))
    if _HEALTH.fullmatch(core):
        return Request("health")
    if _UNDO.fullmatch(core):
        return Request("undo")
    if place := _said(_SORT, core):
        return Request("sort", _PLACES[place])
    if (flow := _FLOW.fullmatch(core)) and (
        name := " ".join((flow["x"] or flow["y"] or flow["z"]).casefold().split())
    ) in workflows:
        return Request("workflow", name)
    for kind, patterns in (("close", _CLOSE), ("open", _OPEN), ("switch", _SWITCH)):
        name = _said(patterns, core)
        if not name or len(name.split()) > 6:
            continue
        if app := match_app(name, apps, aliases):
            return Request(kind, app)
        if kind == "open" and (site := match_site(name, sites)):
            return Request("site", site)
        if kind != "switch" and aliases.get(name, name) in WELL_KNOWN:
            known = aliases.get(name, name)
            may_open = any_app and kind == "open" and known not in _KNOWN_SITES
            return Request("open" if may_open else "not_allowed", known)
    return None


_HOME = (
    re.compile(r"(?:turn|switch) (?P<s>on|off) (?:the |my )?(?P<x>.+)", re.I),
    re.compile(r"(?:turn|switch) (?:the |my )?(?P<x>.+) (?P<s>on|off)", re.I),
    re.compile(
        rf"(?P<x>.+?) (?:ko )?(?P<s>on|off|chalu|band|bandh|jala|bujha|chala)"
        rf"(?: (?:{_DO}|do|dena|dijiye|kijiye|karein))", re.I,
    ),
    re.compile(r"(?P<x>.+?) (?:ko )?(?P<s>jala|bujha|chala)(?:o|iye|na)", re.I),
    re.compile(
        rf"(?P<x>.+?) (?:को )?(?P<s>ऑन|चालू|ऑफ़|ऑफ|बंद|जला|बुझा|चला)"
        rf"(?: (?:{_DO_HINDI}|कीजिए|दो|दीजिए|देना))"
    ),
    re.compile(r"(?P<x>.+?) (?:को )?(?P<s>जला|बुझा|चला)(?:ओ|इए|ना)"),
    re.compile(r"(?P<x>.+) (?P<s>on|off|ऑन|ऑफ|ऑफ़)", re.I),
)
_ON = ("on", "chalu", "jala", "chala", "ऑन", "चालू", "जला", "चला")


def home_request(text: str, devices: Mapping[str, str]) -> Request | None:
    """Find "turn on the kitchen light", but only for a device that the user allowed."""
    core = core_of(text)
    names = {name.casefold(): device for device, name in devices.items()}
    for pattern in _HOME if len(core) <= 120 else ():
        if match := pattern.fullmatch(core):
            wanted = " ".join(match["x"].casefold().split())
            if wanted in names and names[wanted].split(".")[0] in ("light", "switch"):
                state = "on" if match["s"].casefold() in _ON else "off"
                return Request("home", wanted, {"device": names[wanted], "state": state})
    return None
