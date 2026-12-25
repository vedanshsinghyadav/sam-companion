"""What SAM saw last. It is kept in memory for a few minutes, never on disk, and can be dropped."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sam.core.logging_setup import redact_text
from sam.vision.elements import Element
from sam.vision.pictures import Picture
from sam.vision.reading import BestReader, Reading, TesseractReader, TextReader, WindowsReader
from sam.vision.troubles import Trouble, find_troubles
from sam.vision.worker import Job, decoded, run_job

KEEP_S = 300.0
_MODEL_SIDE = 1_600


@dataclass(frozen=True, slots=True)
class Look:
    source: str  # Such as "the window of notepad". Never a title, which may be private.
    reading: Reading
    picture: Picture | None = None
    elements: tuple[Element, ...] = field(default=(), repr=False)

    @property
    def text(self) -> str:
        """The text without passwords and keys that are recognized as such."""
        return redact_text(self.reading.text)

    @property
    def troubles(self) -> list[Trouble]:
        return find_troubles(self.text.splitlines())

    def to_data(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "text": self.text,
            "certainty": self.reading.certainty,
            "reader": self.reader,
            "size": [self.reading.width, self.reading.height],
        }

    @property
    def reader(self) -> str:
        return self.reading.reader


class Eyes:
    """Creating it looks at nothing and starts nothing."""

    def __init__(
        self,
        *,
        on_sight: Callable[[str, bool], None] = lambda what, on: None,
        can_describe: Callable[[], bool] = lambda: False,
        reader: TextReader | None = None,
        job: Job = run_job,
        keep_s: float = KEEP_S,
    ) -> None:
        self.hindi = TesseractReader(job=job)
        self.reader = reader or BestReader(WindowsReader(job), self.hindi)
        self.job = job
        self.can_describe = can_describe
        # The person at the terminal may decide when the camera takes its picture.
        self.camera_wait: Callable[[Callable[[], bool]], bool] | None = None
        self._on_sight = on_sight
        self._keep_s = keep_s
        self._lock = threading.Lock()
        self._last: Look | None = None
        self._timer: threading.Timer | None = None

    @property
    def last(self) -> Look | None:
        with self._lock:
            return self._last

    def show(self, what: str, on: bool) -> None:
        self._on_sight(what, on)

    @contextmanager
    def looking(self, what: str) -> Iterator[None]:
        """Show the sign for as long as SAM looks."""
        self.show(what, True)
        try:
            yield
        finally:
            self.show(what, False)

    def remember(self, look: Look) -> Look:
        """Keep it for follow-up questions. The timer drops it, even if nobody asks again."""
        timer = threading.Timer(self._keep_s, self._expire, args=(look,))
        timer.daemon = True
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._last, self._timer = look, timer
        timer.start()
        return look

    def _expire(self, look: Look) -> None:
        with self._lock:
            if self._last is look:
                self._last = self._timer = None

    def forget(self) -> bool:
        """Drop the picture and its text. True if there was one."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            had, self._last, self._timer = self._last is not None, None, None
        return had

    def for_model(self, picture: Picture, is_cancelled: Callable[[], bool]) -> bytes:
        """A smaller, newly made JPEG file. The model never gets the unknown original."""
        job = {"job": "jpeg", "side": _MODEL_SIDE}
        return decoded(self.job(job, picture.data, is_cancelled=is_cancelled)[0])
