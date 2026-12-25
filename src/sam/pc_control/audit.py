"""The audit log: what SAM was asked to do on the PC, what was approved, and what happened.

Each line holds the hash of the line before it, so a changed or missing line is noticed.
Contents of files, messages, form values, and command output are never written here.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sam.core.logging_setup import redact_text
from sam.memory.errors import MemoryBusyError
from sam.memory.manager import AdvisoryFileLock
from sam.pc_control.errors import PCControlError

_START = "0" * 64
_MAX_BYTES = 2_000_000
_MAX_TEXT = 300


def private_text(text: str) -> str:
    """Shorten a text for the log, without secrets and without the user's name in paths."""
    home = str(Path.home())
    index = text.lower().find(home.lower())
    while index >= 0:
        text = text[:index] + "~" + text[index + len(home) :]
        index = text.lower().find(home.lower())
    text = redact_text(" ".join(text.split()))
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1] + "…"


class AuditLog:
    def __init__(self, path: Path, *, max_bytes: int = _MAX_BYTES) -> None:
        self.path = path
        self._max_bytes = max_bytes
        self._old = path.with_suffix(".old.jsonl")

    def write(self, **entry: Any) -> None:
        """Add one line and make sure that it is on the disk. Raises if that fails."""
        lock = AdvisoryFileLock(self.path.with_suffix(".lock"), timeout_s=3.0)
        try:
            with lock:
                last = self._last_hash(self.path) or self._last_hash(self._old) or _START
                if self.path.exists() and self.path.stat().st_size > self._max_bytes:
                    os.replace(self.path, self._old)
                clean = {k: private_text(v) if isinstance(v, str) else v for k, v in entry.items()}
                line = {"time": datetime.now(tz=UTC).isoformat(timespec="milliseconds")} | clean
                line["previous"] = last
                line["hash"] = _hash(line)
                with self.path.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(json.dumps(line, ensure_ascii=False) + "\n")
                    file.flush()
                    os.fsync(file.fileno())
        except (OSError, MemoryBusyError) as exc:
            raise PCControlError(
                f"The audit log cannot be written ({type(exc).__name__}), so nothing is done."
            ) from exc

    def entries(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return the newest entries, the newest one last."""
        found = [e for path in (self._old, self.path) for e in _read(path) if e is not None]
        return found[-limit:] if limit > 0 else []

    def problem(self) -> str | None:
        """Say where the log was changed from outside, or return None."""
        previous = None
        for path in (self._old, self.path):
            for number, entry in enumerate(_read(path), 1):
                body = {k: v for k, v in (entry or {}).items() if k != "hash"}
                if entry is None or entry.get("hash") != _hash(body):
                    return f"Line {number} of {path.name} was changed or damaged."
                if previous is not None and entry.get("previous") != previous:
                    return f"Something is missing before line {number} of {path.name}."
                previous = entry["hash"]
        return None

    @staticmethod
    def _last_hash(path: Path) -> str:
        """Read only the end of the file. A damaged last line starts no new chain unseen."""
        if not path.is_file():
            return ""
        with path.open("rb") as file:
            file.seek(max(0, path.stat().st_size - 16_384))
            lines = file.read().splitlines()
        try:
            return str(json.loads(lines[-1])["hash"]) if lines else ""
        except (ValueError, KeyError, TypeError):
            return "damaged"


def _hash(line: dict[str, Any]) -> str:
    text = json.dumps(line, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _read(path: Path) -> Iterator[dict[str, Any] | None]:
    """Yield each entry, or None for a line that cannot be read."""
    if not path.is_file():
        return
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                entry = json.loads(line)
            except ValueError:
                entry = None
            yield entry if isinstance(entry, dict) else None
