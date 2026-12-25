"""Conversation data and the interface every language model adapter follows."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class Message:
    """One turn, held only in memory. The text never appears in `repr`, so not in logs."""

    role: Role
    text: str = field(repr=False)
    interrupted: bool = False  # SAM was stopped; `text` holds only what the user received.
    picture: bytes = field(default=b"", repr=False)  # A JPEG file made by SAM's own helper.
    about_look: bool = False  # Told from a picture, so it is forgotten together with it.


@dataclass(frozen=True, slots=True)
class GenerationLimits:
    max_tokens: int = 320
    temperature: float = 0.7
    context_tokens: int = 4096
    timeout_s: float = 60.0  # The longest wait for the next piece of an answer.


class Cancellation:
    """Set once, from any thread. An adapter may register a call that ends a blocking read."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._set = False
        self._action: Callable[[], None] | None = None

    def __bool__(self) -> bool:
        return self._set

    def on_cancel(self, action: Callable[[], None] | None) -> None:
        """Replace the registered call. It runs at once if cancelled already."""
        with self._lock:
            self._action = action
            run = self._set
        if run and action is not None:
            action()

    def cancel(self) -> None:
        with self._lock:
            if self._set:
                return
            self._set = True
            action = self._action
        if action is not None:
            action()


@runtime_checkable
class ChatModel(Protocol):
    """A language model. It only returns text: it cannot run commands or open files."""

    name: str
    is_local: bool

    def problem(self) -> str | None:
        """Say why the model cannot be used right now, or return None. Loads nothing."""
        ...

    def stream(
        self, messages: Sequence[Message], limits: GenerationLimits, cancelled: Cancellation
    ) -> Iterator[str]:
        """Yield the answer piece by piece; end early once `cancelled` is set.

        Raises `ModelUnavailableError` before the first piece if another model may be tried.
        """
        ...

    def prepare(self) -> None:
        """Begin loading in the background because a request is likely soon. Never raises."""
        ...

    def unload(self) -> None:
        """Free the model's memory. Safe to call at any time."""
        ...
