"""Shows a command that SAM mentioned in a form that works when it is pasted into a terminal."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_COMMAND_RE = re.compile(
    r"\bsam (?:pc (?:on|off|allow \w+|status|(?:app|site) add (?:\"[^\"]+\"|[\w.-]*\w))|"
    r"memory (?:init|status))"
)


def ready_to_paste(text: str) -> str:
    """`sam` alone is not known to Windows. Returns "" if `text` has no command."""
    found = _COMMAND_RE.search(text)
    if found is None:
        return ""
    if (Path.cwd() / "sam.cmd").is_file():
        return f".\\{found.group()}"
    return f'& "{sys.executable}" -m {found.group()}'
