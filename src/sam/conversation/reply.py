"""One answer on its way: generated on its own thread, read piece by piece, stoppable."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator

from sam.companion.adapt import Delivery
from sam.conversation.errors import ConversationError, ModelError, ModelTimeoutError
from sam.conversation.interfaces import Cancellation
from sam.conversation.text import sentences
from sam.core.language import Language

logger = logging.getLogger("sam.conversation")

_POLL_S = 0.05
_JOIN_S = 2.0


class Reply:
    """Iterate over it for text pieces, or use `sentences()` for speech.

    Always finish with `close()` or use it as a context manager: that stops the model and
    writes what the user really received into the conversation.
    """

    def __init__(
        self,
        produce: Callable[[Cancellation], Iterator[str]],
        *,
        on_close: Callable[[Reply], None] = lambda _reply: None,
        first_wait_s: float = 60.0,
        next_wait_s: float = 20.0,
        language: Language | None = None,
        delivery: Delivery | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._produce = produce
        self._on_close = on_close
        self._waits = (first_wait_s, next_wait_s)
        self.answer_language = language or Language("english")
        self.delivery = delivery or Delivery()  # How to speak it.
        self._clock = clock
        self._pieces: queue.SimpleQueue[str | BaseException | None] = queue.SimpleQueue()
        self._cancelled = Cancellation()
        self._close_lock = threading.Lock()
        self._closed = False
        self._started = clock()
        self.text = ""  # Everything generated and read so far.
        self.finished = False
        self.error: ConversationError | None = None
        self.model = ""  # Set by the engine: who answered.
        self.quotes: tuple[str, ...] = ()  # Set by the engine: words from a screen in the text.
        self.about_look = False  # Set by the engine: told from a picture.
        self.patient = False  # Set by the engine: the model still loads, so wait longer.
        self.memories_used = 0
        self.first_piece_s: float | None = None
        self.heard: str | None = None
        self._thread = threading.Thread(target=self._run, name="sam-reply", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        source = None
        try:
            source = self._produce(self._cancelled)
            for piece in source:
                if self._cancelled:
                    break
                self._pieces.put(piece)
            self._pieces.put(None)
        except ConversationError as exc:
            self._pieces.put(exc)
        except Exception as exc:  # Any adapter bug; its message may repeat private text.
            logger.warning("The language model failed (%s).", type(exc).__name__)
            self._pieces.put(ModelError(f"The language model failed ({type(exc).__name__})."))
        finally:
            if source is not None and hasattr(source, "close"):
                source.close()

    @property
    def cancelled(self) -> bool:
        return bool(self._cancelled)

    @property
    def interrupted(self) -> bool:
        """True if the user did not get the whole answer."""
        return not self.finished or (self.heard is not None and self.heard != self.text)

    def __iter__(self) -> Iterator[str]:
        """Yield text until the end. Ends quietly if cancelled; raises if the model failed."""
        since = self._clock()
        while not self._cancelled and not self.finished:
            try:
                piece = self._pieces.get(timeout=_POLL_S)
            except queue.Empty:
                wait = self._waits[0 if self.patient or self.first_piece_s is None else 1]
                if self._clock() < since + wait:
                    continue
                piece = ModelTimeoutError(f"No answer came within {wait:g} seconds.")
            if piece is None:
                self.finished = True
                return
            if isinstance(piece, BaseException):
                self.error = piece if isinstance(piece, ConversationError) else None
                self._cancelled.cancel()
                raise piece
            if self.first_piece_s is None:
                self.first_piece_s = self._clock() - self._started
            self.text += piece
            since = self._clock()
            yield piece

    def sentences(self) -> Iterator[str]:
        """Yield speakable sentences as soon as each one is complete."""
        return sentences(self, hindi=self.answer_language.name != "english", quick_start=True)

    def cancel(self) -> None:
        """Stop generating, from any thread. Returns at once."""
        self._cancelled.cancel()

    def close(self, *, heard: str | None = None) -> None:
        """End the reply. `heard` is what was spoken, if that is less than what was generated."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        self._cancelled.cancel()
        self._thread.join(_JOIN_S)
        self.heard = heard
        self._on_close(self)

    def __enter__(self) -> Reply:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
