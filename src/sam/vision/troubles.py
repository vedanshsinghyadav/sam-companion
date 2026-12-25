"""Find errors in a text from the screen, and keep apart what is seen, known, and guessed.

Known means: Windows itself has a text for this code, or it stands in the short list below. Nothing
here changes the computer. The steps are for the user, and checks are the read-only ones of V9.
"""

from __future__ import annotations

import ctypes
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

MAX_TROUBLES = 5

_WORDS = re.compile(
    r"\b(?:error|errors|failed|failure|fatal|exception|traceback|cannot|can[’']?t|could ?n[o’']t|"
    r"could not|unable|denied|refused|invalid|missing|not (?:found|recogni[sz]ed|responding|enough|"
    r"supported|connected|available)|corrupt(?:ed)?|crash(?:ed)?|stopped working|timed out|"
    r"(?-i:[A-Z]\w*(?:Error|Exception))|no such|no module named|"
    r"blocked|expired|incompatible|galti|dikkat)\b|"
    r"त्रुटि|विफल|नहीं (?:मिला|मिली|खुल|हो सका)|गलत|ग़लत",
    re.I,
)
_WARNING = re.compile(r"\b(?:warning|caution|low (?:disk|battery|memory))\b|चेतावनी|सावधान", re.I)
_NO_ERROR = re.compile(r"\b(?:0|no|without) (?:errors?|warnings?|failures?|problems?)\b", re.I)
_HEX = re.compile(r"\b[0Oo][xX]([0-9A-FOa-fo]{8})\b")
_NAMED = re.compile(r"\b(?:ERR|WSAE|DXGI_ERROR|DRIVER|KERNEL)_[A-Z_]{4,60}\b")


@dataclass(frozen=True, slots=True)
class Known:
    pattern: re.Pattern[str]
    meaning: str
    steps: tuple[str, ...]
    check: str = ""  # A read-only action of PC control.


def _k(pattern: str, meaning: str, *steps: str, check: str = "") -> Known:
    return Known(re.compile(pattern, re.I), meaning, steps, check)


_KNOWN = (
    _k(r"no module named|ModuleNotFoundError",
       "Python can't find a package that the program needs.",
       "Activate the right virtual environment.",
       "Then install the package that is named in the message with pip."),
    _k(r"is not recogni[sz]ed as (?:an internal|the name)|command not found|CommandNotFound",
       "The terminal does not know this command.",
       "Look for a typing mistake.",
       "If the program was just installed, open a new terminal.",
       "Otherwise the program is not installed, or its folder is not in PATH."),
    _k(r"running scripts is disabled|PSSecurityException|execution polic",
       "PowerShell does not run scripts because of its execution policy.",
       "Look at the setting with: Get-ExecutionPolicy -List",
       "Change it only for scripts whose source you trust."),
    _k(r"EADDRINUSE|address already in use|port \d+ is (?:already )?in use",
       "Another program already uses this network port.",
       "Close the other copy of the program, or choose another port.", check="system.processes"),
    _k(r"ERR_(?:CONNECTION|NAME_NOT|INTERNET|ADDRESS|NETWORK)|DNS_PROBE|no internet|"
       r"(?:can[’']?t|could not) (?:reach|connect)|connection (?:refused|timed out|reset)",
       "The other computer could not be reached.",
       "Look whether other websites work.",
       "If they do, the problem is on the other side, so try later.",
       "If not, restart the router and look at the network settings.", check="system.network"),
    _k(r"not enough (?:disk )?space|disk (?:is )?full|no space left|ENOSPC|low disk space",
       "The drive is full.",
       "Empty the Recycle Bin and remove big files that you don't need.", check="system.overview"),
    _k(r"out of memory|not enough memory|MemoryError|paging file is too small|OutOfMemory",
       "There is not enough free memory.",
       "Close programs that you don't need, then try again.", check="system.processes"),
    _k(r"access (?:is )?denied|permission denied|EACCES|EPERM|"
       r"requires? (?:administrator|elevation)",
       "Windows did not allow the program to do this.",
       "Look whether the file is open in another program.",
       "Choose a folder of your own, such as Documents.",
       "Start a program as administrator only if you trust it."),
    _k(r"(?:VCRUNTIME|MSVCP|api-ms-win)[\w-]*(?:\.dll)?",
       "A part of the Microsoft Visual C++ runtime is missing.",
       "Install the Visual C++ Redistributable from microsoft.com.",
       "Never download a single DLL file from another website."),
    _k(r"\.dll\b.*(?:missing|not found)|(?:missing|not find)\b.*\.dll",
       "A file that belongs to the program is missing.",
       "Repair or reinstall the program from its own website.",
       "Never download a single DLL file from another website."),
    _k(r"(?:being|in) use(?:d)? by another|sharing violation|EBUSY",
       "Another program has this file open.", "Close that program, then try again.",
       check="apps.running"),
    _k(r"no such file|cannot find the (?:file|path)|FileNotFoundError|ENOENT|file not found",
       "The file or folder is not where the program looks for it.",
       "Check the name and folder for typing mistakes.",
       "Look whether the file was moved or renamed."),
    _k(r"certificate|NET::ERR_CERT|SSL|secure connection failed",
       "The secure connection could not be checked.",
       "Check the date and time of the computer.",
       "Enter nothing on that website until the message is gone."),
    _k(r"\b(?:HTTP )?(?:Error )?404\b|page not found",
       "The website is there, but this page is not.", "Check the address."),
    _k(r"\b(?:HTTP )?(?:Error )?50[0234]\b|bad gateway|service unavailable",
       "The website itself has a problem.", "Wait a few minutes and try again."),
    _k(r"CUDA|nvcuda|graphics driver|DXGI_ERROR|display driver",
       "The graphics card or its driver reported a problem.",
       "Close games and other programs that use the graphics card.",
       "If it stays, update the driver from the website of the maker.", check="system.overview"),
    _k(r"another installation is (?:already )?in progress|installer .* already running",
       "Another installation is still running.",
       "Wait for it to end, or restart the computer once."),
    _k(r"pending (?:restart|reboot)|"
       r"restart (?:your|the) (?:computer|pc|device) to (?:finish|complete)",
       "Windows waits for a restart.", "Save your work and restart the computer."),
    _k(r"SyntaxError|IndentationError|unexpected token|unexpected indent",
       "The program code has a writing mistake at the named line.",
       "Look at that line and the one before it for a missing bracket, colon, or quote."),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Trouble:
    seen: str = field(repr=False)  # Word for word from the screen.
    kind: str = "error"
    code: str = ""
    meaning: str = ""  # Empty if nobody but a model could say something.
    source: str = ""  # "Windows" or "SAM's list".
    steps: tuple[str, ...] = ()
    check: str = ""

    @property
    def quote(self) -> str:
        return self.seen[:200].strip()


def windows_text(code: int) -> str:
    """What Windows itself says about an error code, or ""."""
    buffer = ctypes.create_unicode_buffer(600)
    size = ctypes.windll.kernel32.FormatMessageW(
        0x1000 | 0x200, None, ctypes.c_uint32(code), 0x0409, buffer, len(buffer), None
    ) or ctypes.windll.kernel32.FormatMessageW(
        0x1000 | 0x200, None, ctypes.c_uint32(code), 0, buffer, len(buffer), None
    )  # fmt: skip
    return " ".join(buffer.value.split()) if size else ""


def _code(line: str) -> str:
    """A code such as 0x80070005. A reader often takes the zeros in it for the letter O."""
    if match := _HEX.search(line):
        return "0x" + match[1].upper().replace("O", "0")
    return found[0] if (found := _NAMED.search(line)) else ""


def find_troubles(lines: Iterable[str]) -> list[Trouble]:
    """Return the errors and warnings that stand in these lines, the first ones first."""
    found: list[Trouble] = []
    seen: set[str] = set()
    for line in lines:
        code, plain = _code(line), _NO_ERROR.sub("", line)
        known = next((k for k in _KNOWN if k.pattern.search(plain)), None)
        is_error = bool(code or _WORDS.search(plain))
        if not is_error and not _WARNING.search(plain):
            continue
        meaning, source = (known.meaning, "SAM's list") if known else ("", "")
        if code.startswith("0x") and (text := windows_text(int(code, 16))):
            meaning, source = text, "Windows"
            known = known or next((k for k in _KNOWN if k.pattern.search(text)), None)
        mark = code or " ".join(plain.casefold().split())
        if mark in seen:
            continue
        seen.add(mark)
        found.append(Trouble(
            line, "error" if is_error else "warning", code, meaning, source,
            known.steps if known else (), known.check if known else "",
        ))  # fmt: skip
    # What is known is more useful than what only sounds like an error.
    found.sort(key=lambda t: (t.kind != "error", not t.meaning))
    return found[:MAX_TROUBLES]


def report(troubles: Iterable[Trouble]) -> str:
    parts = []
    for trouble in troubles:
        lines = [f"I see this {trouble.kind}: “{trouble.quote}”"]
        if trouble.meaning:
            lines.append(f"What it means, according to {trouble.source}: {trouble.meaning}")
        else:
            lines.append("I have no certain explanation for it.")
        if trouble.steps:
            lines.append("What you can try:")
            lines += [f"  {n}. {step}" for n, step in enumerate(trouble.steps, 1)]
        if trouble.check:
            lines.append(f"I can check more without changing anything: sam pc do {trouble.check}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)
