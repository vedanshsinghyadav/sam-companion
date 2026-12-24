"""One conversation, held only in memory, and the part of it that a model gets to see."""

from __future__ import annotations

import time
from collections.abc import Callable

from sam.conversation.interfaces import Message
from sam.core.language import Language

MAX_STORED = 100  # Messages. Older ones are forgotten, however short they are.
_MESSAGE_OVERHEAD = 8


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
        self.language: Language | None = None
        self.to_remember = ""  # Waits for the user's yes before it goes to memory.

    def clear(self) -> None:
        self.messages.clear()
        self.topic = self.to_remember = ""
        self.language = None

    def touch(self) -> bool:
        """Note that the session is used now. Returns True if it had expired and was cleared."""
        now = self._clock()
        expired = bool(self.messages) and now - self._last_used > self._idle_s
        self._last_used = now
        if expired:
            self.clear()
        return expired

    def add(self, message: Message) -> None:
        self.messages.append(message)
        del self.messages[:-MAX_STORED]

    def finish(self, asked: Message, answer: Message | None, *, failed: bool) -> None:
        """Put `answer` right after its question. A failed question is dropped, so that
        asking again does not repeat it. Nothing happens if the session was cleared."""
        place = next((i for i, m in enumerate(self.messages) if m is asked), None)
        if place is None:
            return
        if answer is not None:
            self.messages.insert(place + 1, answer)
            del self.messages[:-MAX_STORED]
        elif failed:
            del self.messages[place]

    def window(self, budget: int) -> list[Message]:
        """Return the newest messages that fit in `budget` tokens, starting with the user.

        Neighbours of the same role are joined, because many models need strict turns. The
        newest message is always included; the caller limits its length.
        """
        chosen: list[Message] = []
        for message in reversed(self.messages):
            budget -= estimate_tokens(message.text)
            if chosen and budget < 0:
                break
            chosen.append(message)
        chosen.reverse()
        while len(chosen) > 1 and chosen[0].role != "user":
            chosen.pop(0)
        turns: list[Message] = []
        for message in chosen:
            text = f"{message.text} …" if message.interrupted else message.text
            if turns and turns[-1].role == message.role:
                turns[-1] = Message(message.role, f"{turns[-1].text}\n{text}")
            else:
                turns.append(Message(message.role, text))
        return turns
