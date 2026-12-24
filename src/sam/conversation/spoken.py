"""Connects a reply to the voice: sentences to speak, and a spoken excuse if it fails."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

from sam.conversation.errors import ConversationError
from sam.conversation.reply import Reply


class SpokenReply:
    """Matches `sam.voice.interfaces.SpokenAnswer` without depending on the voice package."""

    def __init__(
        self,
        reply: Reply,
        *,
        excuse: str,
        on_sentence: Callable[[str], None] = lambda _text: None,
        on_problem: Callable[[str], None] = lambda _text: None,
    ) -> None:
        self._reply = reply
        self._excuse = excuse  # Spoken if the model fails before it said anything.
        self._on_sentence = on_sentence
        self._on_problem = on_problem
        self._failed = False
        self.pace = reply.delivery.pace
        self.pause_s = reply.delivery.pause_s

    def sentences(self) -> Iterator[str]:
        said_something = False
        try:
            for sentence in self._reply.sentences():
                said_something = True
                self._on_sentence(sentence)
                yield sentence
        except ConversationError as exc:
            self._failed = True
            self._on_problem(str(exc))
            if not said_something:
                self._on_sentence(self._excuse)
                yield self._excuse

    def cancel(self) -> None:
        self._reply.cancel()

    def close(self, spoken: Sequence[str], *, complete: bool) -> None:
        """Keep in the conversation only what the user could hear."""
        if complete or self._failed:
            self._reply.close()
        else:
            self._reply.close(heard=" ".join(spoken))
