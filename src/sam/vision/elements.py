"""The parts of a window that its program reports: buttons, menus, fields, and dialogs.

They come from the interface that screen readers use. So a name is what the program says about
itself, not a guess from pixels, but it is still only a name: it proves nothing about what a click
will do.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sam.pc_control.errors import BlockedError, PCControlError
from sam.pc_control.windows import exe_of
from sam.vision.worker import Answer

MAX_ELEMENTS = 400
_KINDS = {
    "button": "button", "splitbutton": "button", "hyperlink": "link", "menuitem": "menu item",
    "tabitem": "tab", "checkbox": "checkbox", "radiobutton": "choice", "listitem": "list entry",
    "treeitem": "list entry", "combobox": "selection", "edit": "field", "document": "text area",
    "text": "text", "titlebar": "title", "window": "dialog",
}  # fmt: skip
PRESSABLE = ("button", "link", "menu item", "tab", "checkbox", "choice", "list entry", "selection")
_FRAME = frozenset(("minimize", "maximize", "restore", "close", "system"))

# A label with one of these may spend money, delete, send, install, or change who may do what.
_SENSITIVE = re.compile(
    r"\b(?:pay|buy|purchase|order|checkout|subscribe|donate|transfer|withdraw|bid|sell|trade|"
    r"delete|remove|erase|wipe|format|reset|discard|clear|empty|uninstall|overwrite|replace|"
    r"send|submit|post|publish|share|upload|reply|call|sign|install|update|upgrade|run|execute|"
    r"allow|grant|accept|agree|approve|authori[sz]e|trust|enable|disable|unlock|"
    r"shut ?down|restart|log ?out|sign ?out|yes|ok|okay|confirm|continue|proceed|finish|apply|"
    r"khareed|bhejo|hatao|mitao)\b|भुगतान|खरीद|ख़रीद|हटा|मिटा|भेज|इंस्टॉल|अनुमति|स्वीकार|हाँ|ठीक",
    re.I,
)
# A text or click there can run anything, so no approval makes it safe.
_COMMAND_WINDOWS = frozenset(
    ("cmd.exe", "powershell.exe", "pwsh.exe", "powershell_ise.exe", "windowsterminal.exe",
     "openconsole.exe", "conhost.exe", "wsl.exe", "bash.exe", "mintty.exe", "python.exe",
     "pythonw.exe", "code.exe", "cursor.exe", "devenv.exe", "explorer.exe", "searchhost.exe",
     "startmenuexperiencehost.exe", "wscript.exe", "mshta.exe", "putty.exe")
)  # fmt: skip
# The same kinds of programs have many names and versions.
_COMMAND_FAMILY = re.compile(
    r"(?:python|pythonw|pwsh|node|idle)[\d.]*|code.*|cursor.*|.*codium.*|windsurf.*|zed|claude.*|"
    r"(?:pycharm|idea|webstorm|phpstorm|goland|clion|rider|rubymine|datagrip|dataspell|rustrover|"
    r"studio|eclipse)(?:64)?|sublime_text|notepad\+\+|n?vim.*|gvim|emacs.*|spyder.*|jupyter.*|"
    r"alacritty|wezterm.*|conemu.*|cmder|hyper|tabby|warp|kitty|mobaxterm.*|terminus|"
    r".*terminal.*|git-bash|ubuntu.*|debian|cscript|autohotkey.*|dbeaver.*|ssms",
)
_BROWSER_FAMILY = re.compile(
    r"librewolf|waterfox|floorp|thorium|palemoon|duckduckgo|browser|tor|.*browser|chrome.*|"
    r"msedge.*|firefox.*|opera.*|brave.*|vivaldi.*|maxthon|slimjet|epic|sidekick|dia"
)
# They protect the computer or its accounts, or manage it.
_CLOSED = frozenset(
    ("sechealthui.exe", "consent.exe", "credentialuibroker.exe", "logonui.exe", "lsass.exe",
     "regedit.exe", "mmc.exe", "taskmgr.exe", "gpedit.exe", "msconfig.exe", "systemsettings.exe",
     "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe")
)  # fmt: skip
_BROWSERS = frozenset(
    ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe",
     "arc.exe", "chromium.exe", "iexplore.exe", "msedgewebview2.exe", "comet.exe", "zen.exe")
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Element:
    id: str
    kind: str
    name: str = field(repr=False)
    enabled: bool
    password: bool
    box: tuple[int, int, int, int]
    raw: str = field(default="", repr=False)  # The name with every space, to find it again.

    @property
    def can_press(self) -> bool:
        return self.kind in PRESSABLE and self.enabled and bool(self.name) and not self.password


def to_elements(answer: Answer) -> tuple[Element, ...]:
    found = answer.get("elements") or []
    elements = []
    try:
        for item in (found if isinstance(found, list) else [found])[:MAX_ELEMENTS]:
            kind = _KINDS.get(str(item["kind"]))
            if kind is None:
                continue
            raw = str(item.get("name") or "")
            name = " ".join(raw.split())
            name = "".join(c for c in name if c.isprintable())[:200]
            left, top, right, bottom = (int(value) for value in item["box"])
            elements.append(Element(
                str(item["id"]), kind, name, item["enabled"] is True, item["password"] is not False,
                (left, top, right, bottom), raw,
            ))  # fmt: skip
    except (KeyError, TypeError, ValueError, OverflowError):
        raise PCControlError("The window gave an answer that I don't understand.") from None
    return tuple(elements)


def summary(elements: Sequence[Element]) -> dict[str, list[str]]:
    """What is there, by kind. What a password field holds is never read."""
    kinds: dict[str, list[str]] = {}
    for element in elements:
        if element.kind in ("text", "title") or element.name.casefold() in _FRAME:
            continue
        name = "(password field)" if element.password else element.name or "(no name)"
        if not element.enabled:
            name += " (grey)"
        names = kinds.setdefault(element.kind, [])
        if name not in names:
            names.append(name)
    return kinds


def told(kinds: dict[str, list[str]], limit: int = 8) -> str:
    parts = []
    for kind, names in kinds.items():
        more = f" and {len(names) - limit} more" if len(names) > limit else ""
        parts.append(f"{kind}: {', '.join(names[:limit])}{more}")
    return "; ".join(parts)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return " ".join(text.replace("&", "").casefold().strip(" .…:").split())


def pick(elements: Iterable[Element], name: str, *, field_: bool = False) -> Element:
    """The one element that is meant. Never guesses between two."""
    wanted = _plain(name)
    usable = [
        e for e in elements
        if (e.kind in ("field", "text area") and e.enabled and not e.password if field_
            else e.can_press)
    ]  # fmt: skip
    hits = [e for e in usable if _plain(e.name) == wanted]
    what = "field" if field_ else "button"
    if not hits:
        names = ", ".join(dict.fromkeys(e.name for e in usable if e.name)) or "none"
        raise PCControlError(
            f"I found no {what} called '{name[:60]}'. There is: {names[:400]}.",
            log=f"the {what} was not found",
        )
    if len(hits) > 1:
        raise PCControlError(
            f"There are {len(hits)} of them called '{name[:60]}', so I can't tell which.",
            log=f"more than one {what} has this name",
        )
    return hits[0]


def is_sensitive(label: str) -> bool:
    return bool(_SENSITIVE.search(label))


def check_program(pid: int) -> str:
    """Refuse windows where a click or a text could do anything. Returns the program's name."""
    exe = os.path.basename(exe_of(pid)).casefold()
    if not exe or exe == "applicationframehost.exe":  # The frame of an unknown Store app.
        raise BlockedError("I can't tell which program this window belongs to.")
    if exe in _CLOSED:
        raise BlockedError(f"{exe} protects or manages the computer, so I don't touch it.")
    name = exe.removesuffix(".exe")
    if exe in _BROWSERS or _BROWSER_FAMILY.fullmatch(name):
        raise BlockedError(
            "I don't click in your own browser. In my own window I can fill in forms: "
            "sam pc do browser.open url=…"
        )
    if exe in _COMMAND_WINDOWS or _COMMAND_FAMILY.fullmatch(name):
        raise BlockedError(f"In {exe} a text or click can run programs, so I leave it alone.")
    return name


def as_data(elements: Sequence[Element]) -> list[dict[str, Any]]:
    return [
        {"kind": e.kind, "name": "" if e.password else e.name, "enabled": e.enabled,
         "password": e.password, "box": list(e.box)}
        for e in elements
    ]  # fmt: skip
