"""Notices crashes, and writes a report that the user may read and pass on."""

from __future__ import annotations

import json
import platform
import re
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import sam
from sam.core.app import SamApp
from sam.core.config import atomic_write_json
from sam.core.logging_setup import redact_text

CRASHES_FOR_SAFE_START = 2
SETTLED_S = 30.0  # After this long a start counts as a good one.
_LOG_LINES = 80
_NEXT_ENTRY = re.compile(r"\n(?=\d{4}-\d\d-\d\dT)")  # One may have several lines.
_PRIVATE = ("folders", "apps", "sites", "phones", "home", "workflows", "own_server", "phrases",
            "custom_modes", "custom_mode", "input_device", "output_device")  # fmt: skip
_PACKAGES = ("psutil", "cryptography", "numpy", "sounddevice", "faster-whisper", "kokoro-onnx",
             "piper-tts", "sherpa-onnx")  # fmt: skip
# A message about one of these settings repeats the names that the user gave. A name may contain
# any sign, so all that follows is hidden.
_NAMES = re.compile(
    r"\b(pc\.(?:folders|apps|sites|phones|home|workflows)|companion\.custom_modes?"
    r"|voice\.wake\.phrases|conversation\.own_server)\b.*",
    re.DOTALL,
)


class CrashGuard:
    """Counts starts that ended without a goodbye before they settled."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "desktop_state.json"
        self._began = time.monotonic()
        self._settled = False
        self.crashes = 0

    def begin(self) -> bool:
        """Note this start. True means: be careful, the last ones ended badly."""
        try:
            old = json.loads(self._path.read_text(encoding="utf-8"))
            self.crashes = int(old["crashes"]) + 1 if old["starting"] else 0
        except (OSError, ValueError, KeyError, TypeError):
            self.crashes = 0
        self._write(starting=True)
        return self.crashes >= CRASHES_FOR_SAFE_START

    def settle(self) -> bool:
        """Call now and then. True once, when SAM has run well for a while."""
        if self._settled or time.monotonic() - self._began < SETTLED_S:
            return False
        self._settled = True
        self._write(starting=False)
        return True

    def end(self) -> None:
        self._write(starting=False)

    def _write(self, *, starting: bool) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                self._path, {"starting": starting, "crashes": self.crashes if starting else 0}
            )
        except OSError:
            return  # Only a convenience: SAM also works without it.


def _hidden(value: Any) -> Any:
    """How much there is, but not what."""
    if isinstance(value, dict | list):
        return f"({len(value)} entries, not shown)"
    return "(set, not shown)" if value else value


def _public(config: Any) -> Any:
    if not isinstance(config, dict):
        return config
    return {k: _hidden(v) if k in _PRIVATE else _public(v) for k, v in config.items()}


def _without_names(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _without_names(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_names(item) for item in value]
    return _NAMES.sub(r"\1 (not shown)", value) if isinstance(value, str) else value


def _clean(text: str, app: SamApp) -> str:
    """Take the names of folders and of the user out of a text."""
    for place, name in ((str(app.paths.root), "<SAM>"), (str(Path.home()), "<HOME>")):
        for shape in (place, place.replace("\\", "\\\\"), place.replace("\\", "/")):
            text = re.sub(re.escape(shape), name, text, flags=re.IGNORECASE)
    return text


def report(app: SamApp) -> str:
    """Versions, health, settings without private values, and the end of the log."""
    packages = {}
    for name in _PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = "not installed"
    found = app.diagnose()
    data = {
        "sam": sam.__version__, "windows": platform.version(),
        "python": platform.python_version(), "packages": packages,
        "health": _without_names(found["health"]), "modules": found["modules"],
        "resources": found["resources"], "settings": _public(app.config),
    }  # fmt: skip
    try:
        log = _NEXT_ENTRY.split(app.paths.log_file.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        log = []
    text = "\n".join([
        "SAM report", datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
        "Made on this computer and sent to nobody. Please read it before you pass it on.",
        "It contains no notes, no conversations, no keys, and no names of folders.", "",
        json.dumps(data, indent=2, ensure_ascii=False, default=str), "", "The end of the log:",
        *(_without_names(redact_text(line)) for line in log[-_LOG_LINES:]), "",
    ])  # fmt: skip
    return _clean(text, app)
