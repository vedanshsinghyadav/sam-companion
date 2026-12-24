"""SAM's conversation engine: understands a message in context and starts an answer.

Rules enforced here:
- Conversations live in memory only and are never logged. Only an explicit yes from the
  user puts one note into encrypted memory.
- Sessions never share anything.
- One answer at a time. A new message stops the previous answer.
- A model only returns text. Nothing it writes is executed.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from sam.conversation.errors import (
    ConversationError,
    ConversationInputError,
    ModelError,
    ModelUnavailableError,
)
from sam.conversation.intents import Intent, Understood, understand
from sam.conversation.interfaces import Cancellation, ChatModel, GenerationLimits, Message
from sam.conversation.phrases import say
from sam.conversation.prompt import build_system_prompt, reply_language
from sam.conversation.recall import MAX_NOTE_CHARS, MemoryLink, is_secret
from sam.conversation.reply import Reply
from sam.conversation.session import Session, estimate_tokens
from sam.conversation.text import without_thinking
from sam.core.language import Language, detect_language
from sam.personality.loader import PersonalityConstitution

logger = logging.getLogger("sam.conversation")

MAX_MESSAGE_CHARS = 8_000
_MAX_TOPIC_CHARS = 160


@dataclass(frozen=True, slots=True)
class EngineSettings:
    context_tokens: int = 4096
    max_reply_tokens: int = 320
    temperature: float = 0.7
    first_wait_s: float = 60.0
    next_wait_s: float = 20.0
    idle_s: float = 1800.0
    mode: str = "companion"
    style: dict[str, Any] = field(
        default_factory=lambda: {
            "language_mix": "mirror",
            "warmth": "balanced",
            "playfulness": "moderate",
            "response_length": "adaptive",
        }
    )


class ConversationEngine:
    """Creating it loads nothing. `models` are tried in order until one can answer."""

    def __init__(
        self,
        models: Sequence[ChatModel],
        constitution: PersonalityConstitution,
        *,
        memory: MemoryLink | None = None,
        settings: EngineSettings | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.models = list(models)
        self._constitution = constitution
        self.memory = memory or MemoryLink(None)
        self.settings = settings or EngineSettings()
        self._clock = clock
        self._lock = threading.RLock()
        self._active: Reply | None = None
        self._stopped = False

    # Sessions

    def new_session(self) -> Session:
        return Session(idle_s=self.settings.idle_s, clock=self._clock)

    # Readiness

    def problems(self) -> dict[str, str | None]:
        """Say for each model why it cannot answer now, or None. Loads nothing."""
        return {model.name: model.problem() for model in self.models}

    def prepare(self) -> None:
        """Begin loading the first usable model, because a message is likely soon.

        Returns at once: the first check of the graphics card alone can take seconds.
        """
        threading.Thread(target=self._prepare, name="sam-model-prepare", daemon=True).start()

    def _prepare(self) -> None:
        with self._lock:  # So that nothing is started after `close()`.
            for model in [] if self._stopped else self.models:
                if model.problem() is None:
                    model.prepare()
                    return

    # Answering

    def ask(self, session: Session, text: str, *, spoken: bool = False) -> Reply:
        """Start answering `text`. The previous answer, if any, is stopped first."""
        text = _clean(text)
        with self._lock:
            if self._stopped:
                raise ConversationError("The conversation engine is shut down.")
            if self._active is not None:
                self._active.close()
            session.touch()
            heard = detect_language(text)
            language = reply_language(
                heard,
                session.language,
                str(self.settings.style["language_mix"]),
                spoken=spoken,
            )
            session.language = heard or session.language
            understood = understand(text)
            fixed = self._fixed_answer(session, understood, language)
            if fixed is not None:
                reply = self._start(session, text, language, lambda _reply, _cancel: iter([fixed]))
            else:
                reply = self._start_model(session, text, understood, language, spoken=spoken)
            self._active = reply
            return reply

    def _fixed_answer(
        self, session: Session, understood: Understood, language: Language
    ) -> str | None:
        """Answer without a model where the result must not depend on one."""
        waiting, session.to_remember = session.to_remember, ""
        if waiting and understood.intent is Intent.YES:
            saved = self.memory.save(waiting)
            return say("saved" if saved.ok else saved.reason, language)
        if waiting and understood.intent is Intent.NO:
            return say("not_saved", language)
        if understood.intent is Intent.RESET:
            session.clear()
            return say("reset", language)
        if understood.intent is Intent.REMEMBER:
            state = self.memory.available()
            if state != "ready":
                return say(state, language)
            if is_secret(understood.detail):
                return say("secret", language)
            if len(understood.detail) > MAX_NOTE_CHARS:
                return say("too_long", language)
            session.to_remember = understood.detail
            return say("confirm", language, note=understood.detail)
        if understood.intent is Intent.RECALL:
            state = self.memory.available()
            if state != "ready":
                return say(state, language)
            notes = self.memory.everything()
            if notes is None:
                return say("failed", language)
            return say("notes", language, note="; ".join(notes)) if notes else say(
                "no_notes", language
            )
        if understood.needs_context and not session.topic:
            return say("about_what", language)
        return None

    def _start_model(
        self,
        session: Session,
        text: str,
        understood: Understood,
        language: Language,
        *,
        spoken: bool,
    ) -> Reply:
        follow_up = understood.intent is Intent.FOLLOW_UP
        topic = session.topic if follow_up else ""
        if understood.intent is Intent.TALK:
            session.topic = text[:_MAX_TOPIC_CHARS]
        settings = self.settings

        def produce(reply: Reply, cancelled: Cancellation) -> Iterator[str]:
            notes = self.memory.recall(f"{topic} {text}".strip())
            reply.memories_used = len(notes)
            system = build_system_prompt(
                self._constitution,
                mode=settings.mode,
                style=settings.style,
                language=language,
                spoken=spoken,
                topic=topic,
                memories=notes,
            )
            budget = settings.context_tokens - settings.max_reply_tokens - estimate_tokens(system)
            if estimate_tokens(text) > budget:
                raise ConversationInputError("The message is too long for the language model.")
            messages = [Message("system", system), *session.window(budget)]
            limits = GenerationLimits(
                max_tokens=settings.max_reply_tokens,
                temperature=settings.temperature,
                context_tokens=settings.context_tokens,
                timeout_s=settings.first_wait_s,
            )
            yield from without_thinking(self._generate(reply, messages, limits, cancelled))

        return self._start(session, text, language, produce)

    def _start(
        self,
        session: Session,
        text: str,
        language: Language,
        produce: Callable[[Reply, Cancellation], Iterator[str]],
    ) -> Reply:
        asked = Message("user", text)
        session.add(asked)
        ready = threading.Event()
        box: list[Reply] = []

        def run(cancelled: Cancellation) -> Iterator[str]:
            ready.wait()
            return produce(box[0], cancelled)

        def finish(reply: Reply) -> None:
            self._record(session, asked, reply)

        reply = Reply(
            run,
            on_close=finish,
            first_wait_s=self.settings.first_wait_s,
            next_wait_s=self.settings.next_wait_s,
            language=language,
        )
        box.append(reply)
        ready.set()
        return reply

    def _record(self, session: Session, asked: Message, reply: Reply) -> None:
        """Keep only what the user received, right after the message that it answers."""
        with self._lock:
            if self._active is reply:
                self._active = None
            received = (reply.text if reply.heard is None else reply.heard).strip()
            answer = Message("assistant", received, interrupted=reply.interrupted)
            session.finish(asked, answer if received else None, failed=reply.error is not None)

    def _generate(
        self,
        reply: Reply,
        messages: list[Message],
        limits: GenerationLimits,
        cancelled: Cancellation,
    ) -> Iterator[str]:
        """Try each model in order. Once one has started to answer, no other takes over."""
        reasons = []
        for model in self.models:
            started = self._clock()
            empty = True
            try:
                for piece in model.stream(messages, limits, cancelled):
                    if empty and piece:
                        reply.model, empty = model.name, False
                    yield piece
            except ModelUnavailableError as exc:
                if not empty:
                    raise
                logger.warning("Model '%s' is not available.", model.name)
                reasons.append(str(exc))
                continue
            if empty and not cancelled:
                raise ModelError("The language model returned an empty answer.")
            logger.info("Answer from '%s' in %.2f s.", model.name, self._clock() - started)
            return
        raise ModelUnavailableError(
            " ".join(dict.fromkeys(reasons)) or "No language model is set up. See: sam chat status"
        )

    # Lifecycle

    def stop_answer(self) -> None:
        """Stop the current answer, from any thread."""
        reply = self._active
        if reply is not None:
            reply.cancel()

    def close(self) -> None:
        """Stop answering and free every model."""
        with self._lock:
            self._stopped = True
            if self._active is not None:
                self._active.close()
        for model in self.models:
            model.unload()


def _clean(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ConversationInputError("The message is empty.")
    text = "".join(c for c in text if c.isprintable() or c in "\n\t").strip()
    if not any(c.isalnum() for c in text):
        raise ConversationInputError("The message has no words.")
    if len(text) > MAX_MESSAGE_CHARS:
        raise ConversationInputError(f"The message is too long (limit {MAX_MESSAGE_CHARS}).")
    return text
