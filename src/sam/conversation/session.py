"""One conversation, held only in memory, and the part of it that a model gets to see."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from sam.companion.adapt import Mood
from sam.conversation.interfaces import Message
from sam.core.language import Language

MAX_STORED = 100  # Messages. Older ones are forgotten, however short they are.
_MESSAGE_OVERHEAD = 8
_YES_WITHIN_S = 120.0


def estimate_tokens(text: str) -> int:
    """Guess the token count on the high side: about 3 bytes per token, so 1 Hindi letter."""
    return len(text.encode("utf-8")) // 3 + _MESSAGE_OVERHEAD


class Session:
    """Nothing here is written to disk or shared with another session."""

    def __init__(
        self, *, idle_s: float = 1800.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._idle_s = idle_s
        self._clock = clock
        self._last_used = clock()
        self.messages: list[Message] = []
        self.topic = ""  # The last message that stood on its own, for later follow-ups.
        self.has_answers = False  # Something was said that "why?" could refer to.
        self.acted = False  # Something was tried on the PC.
        self.chosen_language: Language | None = None  # "Reply in Hindi", until changed.
        self.language: Language | None = None
        self.mode = ""  # Chosen in this conversation; empty means the one from the settings.
        self.mood = Mood()
        self._to_remember = ""
        self._to_forget = ("", "")
        self._to_do: Any = None
        self._asked_at = 0.0

    def clear(self) -> None:
        self.messages.clear()
        self.topic = self._to_remember = self.mode = ""
        self._to_forget = ("", "")
        self._to_do = None
        self.mood.clear()
        self.has_answers = self.acted = False
        self.language = self.chosen_language = None

    def forget_looks(self) -> None:
        """Drop what was told from a picture that SAM no longer has in mind."""
        self.messages = [
            Message(m.role, "…", interrupted=m.interrupted) if m.about_look else m
            for m in self.messages
        ]

    def ask_to_remember(self, note: str) -> None:
        """Note that the user was asked, and has heard, whether to keep `note`."""
        self._to_remember, self._asked_at = note, self._clock()
        self._to_forget, self._to_do = ("", ""), None

    def ask_to_forget(self, memory_id: str, note: str) -> None:
        """Note that the user was asked, and has heard, whether to delete this saved note."""
        self._to_forget, self._asked_at = (memory_id, note), self._clock()
        self._to_remember, self._to_do = "", None

    def ask_to_do(self, pending: Any) -> None:
        """Note that the user was asked, and has heard, whether to do this on the PC."""
        self._to_do, self._asked_at = pending, self._clock()
        self._to_remember, self._to_forget = "", ("", "")

    @property
    def waits_for_yes(self) -> bool:
        """True while SAM asked something that a yes or no answers."""
        asked = self._to_do is not None or self._to_remember or self._to_forget[0]
        return bool(asked) and self._clock() - self._asked_at <= _YES_WITHIN_S

    def take_to_do(self) -> Any:
        """Return the action that waits for a yes, once, and only for a short time."""
        pending, self._to_do = self._to_do, None
        return pending if self._clock() - self._asked_at <= _YES_WITHIN_S else None

    def take_to_forget(self) -> tuple[str, str]:
        """Return the id and text of the note that waits for a yes, once."""
        waiting, self._to_forget = self._to_forget, ("", "")
        return waiting if self._clock() - self._asked_at <= _YES_WITHIN_S else ("", "")

    def take_to_remember(self) -> str:
        """Return the note that waits for a yes, once, and only for a short time."""
        note, self._to_remember = self._to_remember, ""
        return note if self._clock() - self._asked_at <= _YES_WITHIN_S else ""

    def touch(self) -> bool:
        """Note that the session is used now. Returns True if it had expired and was cleared."""
        now = self._clock()
        expired = now - self._last_used > self._idle_s
        self._last_used = now
        if expired:
            self.clear()
        return expired

    def add(self, message: Message) -> None:
        self.messages.append(message)
        del self.messages[:-MAX_STORED]

    def finish(self, asked: Message, answer: Message | None, *, failed: bool) -> None:
        """Put `answer` right after its question. A failed question is dropped, so that
        asking again does not repeat it. One that was cancelled before the first word gets an
        empty answer, so that the model sees it as given up. Nothing happens if the session
        was cleared."""
        place = next((i for i, m in enumerate(self.messages) if m is asked), None)
        if place is None:
            return
        if answer is None and failed:
            del self.messages[place]
            return
        self.messages.insert(place + 1, answer or Message("assistant", "", interrupted=True))
        del self.messages[:-MAX_STORED]

    def window(self, budget: int) -> list[Message]:
        """Return the newest messages that fit in `budget` tokens. See `window()` below."""
        return window(self.messages, budget)


def window(messages: Sequence[Message], budget: int) -> list[Message]:
    """Return the newest messages that fit in `budget` tokens, starting with the user.

    Neighbours of the same role are joined, because many models need strict turns. The
    newest message is always included; the caller limits its length.
    """
    chosen: list[Message] = []
    for message in reversed(messages):
        budget -= estimate_tokens(message.text)
        if chosen and budget < 0:
            break
        chosen.append(message)
    chosen.reverse()
    while len(chosen) > 1 and chosen[0].role != "user":
        chosen.pop(0)
    turns: list[Message] = []
    for message in chosen:
        text = f"{message.text} …".strip() if message.interrupted else message.text
        if turns and turns[-1].role == message.role:
            turns[-1] = Message(message.role, f"{turns[-1].text}\n{text}")
        else:
            turns.append(Message(message.role, text))
    return turns
