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
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any

from sam.conversation.errors import (
    ConversationError,
    ConversationInputError,
    ModelError,
    ModelUnavailableError,
)
from sam.conversation.intents import Intent, Understood, confirmation, understand
from sam.conversation.interfaces import Cancellation, ChatModel, GenerationLimits, Message
from sam.conversation.phrases import say
from sam.conversation.prompt import (
    build_system_prompt,
    language_rule,
    reply_language,
    requested_language,
)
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

_WARM_UP_S = 10.0
_NEXT_MESSAGE_TOKENS = 100  # Room for a usual message and the language rule.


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
        self._warming: tuple[threading.Thread, Cancellation] | None = None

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

    def warm_up(self, session: Session) -> None:
        """Let the model read the conversation so far, because a message is about to end.

        A graphics card that was idle needs over half a second to get going. The model writes
        one word that nobody gets. Returns at once, and does nothing if the engine is busy.
        """
        if not self._lock.acquire(blocking=False):
            return
        try:
            busy = self._warming is not None and self._warming[0].is_alive()
            if self._stopped or busy or self._active is not None:
                return
            session.touch()
            # The same text as in the coming request, or the model would have to read it twice.
            choice = session.chosen_language
            language = reply_language(
                choice,
                session.language,
                "mirror" if choice else str(self.settings.style["language_mix"]),
                spoken=True,
            )
            system = build_system_prompt(
                self._constitution,
                mode=self.settings.mode,
                style=self.settings.style,
                language=language,
                spoken=True,
            )
            budget = self.settings.context_tokens - self.settings.max_reply_tokens
            budget -= estimate_tokens(system) + _NEXT_MESSAGE_TOKENS
            messages = [Message("system", system), *session.window(budget)]
            if messages[-1].role != "user":
                messages.append(Message("user", "…"))
            cancelled = Cancellation()

            def run() -> None:
                limits = GenerationLimits(1, 0.0, self.settings.context_tokens, _WARM_UP_S)
                with suppress(ConversationError):  # The real request reports it.
                    model = next((m for m in self.models if m.problem() is None), None)
                    stays = getattr(model, "stays_loaded", True)
                    if model is not None and stays and not cancelled:
                        for _ in model.stream(messages, limits, cancelled):
                            pass

            thread = threading.Thread(target=run, name="sam-model-warm-up", daemon=True)
            self._warming = (thread, cancelled)
            thread.start()
        finally:
            self._lock.release()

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
            language = self._choose_language(session, text, spoken=spoken)
            understood = understand(text)
            fixed = self._fixed_answer(session, text, understood, language)
            if fixed is not None:
                answer, note = fixed

                def delivered() -> None:  # Only a question that was heard can get a yes.
                    if note:
                        session.ask_to_remember(note)

                reply = self._start(
                    session, text, language, lambda _r, _c: iter([answer]), delivered=delivered
                )
            else:
                if self._warming is not None:
                    self._warming[1].cancel()  # The model does one thing at a time.
                reply = self._start_model(session, text, understood, language, spoken=spoken)
            self._active = reply
            return reply

    def _choose_language(self, session: Session, text: str, *, spoken: bool) -> Language:
        heard = detect_language(text)
        wanted, lasting = requested_language(text, heard)
        if wanted is not None and lasting:
            session.chosen_language = wanted
        choice = wanted or session.chosen_language
        language = reply_language(
            choice or heard,
            session.language,
            "mirror" if choice else str(self.settings.style["language_mix"]),
            spoken=spoken,
        )
        session.language = heard or session.language
        return language

    def _fixed_answer(
        self, session: Session, text: str, understood: Understood, language: Language
    ) -> tuple[str, str] | None:
        """Answer without a model where the result must not depend on one.

        Returns the answer and, if it asks whether to remember something, the exact note.
        """
        if waiting := session.take_to_remember():
            choice = confirmation(text)
            if choice == "yes":
                saved = self.memory.save(waiting)
                return say("saved" if saved.ok else saved.reason, language), ""
            if choice == "no":
                return say("not_saved", language), ""
            if choice == "unclear" and understood.intent is not Intent.REMEMBER:
                return say("confirm", language, note=waiting), waiting
        if understood.intent is Intent.RESET:
            session.clear()
            return say("reset", language), ""
        if understood.intent is Intent.REMEMBER:
            return self._ask_to_remember(session, understood.detail, language)
        if understood.intent is Intent.RECALL:
            state = self.memory.available()
            if state != "ready":
                return say(state, language), ""
            notes = self.memory.everything()
            if notes is None:
                return say("failed", language), ""
            if not notes:
                return say("no_notes", language), ""
            return say("notes", language, note="; ".join(notes)), ""
        if understood.needs_context and not session.has_answers:
            return say("about_what", language), ""
        return None

    def _ask_to_remember(
        self, session: Session, note: str, language: Language
    ) -> tuple[str, str]:
        state = self.memory.available()
        if state != "ready":
            return say(state, language), ""
        if not note:  # "Remember this" means what the user said just before.
            said = [m.text for m in session.messages if m.role == "user"]
            note = " ".join(said[-1].split()) if said else ""
        if not note:
            return say("what_note", language), ""
        if is_secret(note):
            return say("secret", language), ""
        if len(note) > MAX_NOTE_CHARS:
            return say("too_long", language), ""
        return say("confirm", language, note=note), note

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
        topic, before = session.topic if follow_up else "", session.topic
        if understood.intent is Intent.TALK or not session.topic:
            session.topic = text[:_MAX_TOPIC_CHARS]
        settings = self.settings

        def produce(reply: Reply, cancelled: Cancellation) -> Iterator[str]:
            notes = self.memory.recall(f"{topic} {text}".strip())
            reply.memories_used = len(notes)

            def instructions(topic: str) -> str:
                return build_system_prompt(
                    self._constitution,
                    mode=settings.mode,
                    style=settings.style,
                    language=language,
                    spoken=spoken,
                    topic=topic,
                    memories=notes,
                )

            system = instructions(topic)
            rule = f"\n\n({language_rule(language)})"
            budget = settings.context_tokens - settings.max_reply_tokens
            budget -= estimate_tokens(system + rule)
            if estimate_tokens(text) > budget:
                raise ConversationInputError("The message is too long for the language model.")
            recent = session.window(budget)
            if any(topic in m.text for m in recent if m.role == "user"):
                system = instructions("")  # The model can see it, and judge better than a rule.
            newest = replace(recent[-1], text=recent[-1].text + rule)
            messages = [Message("system", system), *recent[:-1], newest]
            limits = GenerationLimits(
                max_tokens=settings.max_reply_tokens,
                temperature=settings.temperature,
                context_tokens=settings.context_tokens,
                timeout_s=settings.first_wait_s,
            )
            empty = True
            for piece in without_thinking(self._generate(reply, messages, limits, cancelled)):
                empty = empty and not piece.strip()
                yield piece
            if empty and not cancelled:
                raise ModelError("The language model returned an empty answer.")

        def failed() -> None:
            if session.topic == text[:_MAX_TOPIC_CHARS]:
                session.topic = before

        def delivered() -> None:
            session.has_answers = True

        return self._start(session, text, language, produce, delivered=delivered, failed=failed)

    def _start(
        self,
        session: Session,
        text: str,
        language: Language,
        produce: Callable[[Reply, Cancellation], Iterator[str]],
        *,
        delivered: Callable[[], None],
        failed: Callable[[], None] = lambda: None,
    ) -> Reply:
        """`delivered` runs if the user got the whole answer, `failed` if there was none."""
        asked = Message("user", text)
        session.add(asked)
        ready = threading.Event()
        box: list[Reply] = []

        def run(cancelled: Cancellation) -> Iterator[str]:
            ready.wait()
            return produce(box[0], cancelled)

        def finish(reply: Reply) -> None:
            self._record(session, asked, reply, delivered, failed)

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

    def _record(
        self,
        session: Session,
        asked: Message,
        reply: Reply,
        delivered: Callable[[], None],
        failed: Callable[[], None],
    ) -> None:
        """Keep only what the user received, right after the message that it answers."""
        with self._lock:
            if self._active is reply:
                self._active = None
            received = (reply.text if reply.heard is None else reply.heard).strip()
            answer = Message("assistant", received, interrupted=reply.interrupted)
            known = any(message is asked for message in session.messages)
            session.finish(asked, answer if received else None, failed=reply.error is not None)
            if known and received and not reply.interrupted:
                delivered()
            elif known and not received and reply.error is not None:
                failed()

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
            warming = self._warming
        if warming is not None:  # Or it could start a model again after the end.
            warming[1].cancel()
            warming[0].join()
        for model in self.models:
            model.unload()


def _clean(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ConversationInputError("The message is empty.")
    text = "".join(" " if c.isspace() and c not in "\n\t" else c for c in text)
    text = "".join(c for c in text if c.isprintable() or c in "\n\t").strip()
    if not any(c.isalnum() for c in text):
        raise ConversationInputError("The message has no words.")
    if len(text) > MAX_MESSAGE_CHARS:
        raise ConversationInputError(f"The message is too long (limit {MAX_MESSAGE_CHARS}).")
    return text
