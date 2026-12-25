"""Seeing in a conversation: SAM looks, says what is certain, and lets her model explain it.

The text she found is only material for the model. The user's own words are the one request.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from sam.conversation.phrases import say
from sam.core.language import Language
from sam.pc_control.engine import ActionEngine
from sam.pc_control.errors import CancelledError, NotAllowedError, PCControlError
from sam.pc_control.policy import Policy
from sam.pc_control.requests import Request
from sam.vision.eyes import Eyes, Look
from sam.vision.requests import understand_look
from sam.vision.troubles import Trouble, report

LOOKS = ("look", "trouble", "copied", "again", "parts", "person", "forget_look")
_MAX_SPOKEN = 300
_LITTLE_TEXT = 40
_RULES = (
    " Say so if the text does not tell. Recognize nobody, and never guess a person's identity, "
    "feelings, age, origin, religion, or health."
)


@dataclass(frozen=True, slots=True)
class Seen:
    """What a look brought. `said` is certain; the model may add to it from `material`."""

    said: str
    task: str = ""
    material: str = field(default="", repr=False)
    picture: bytes = field(default=b"", repr=False)  # For a model that can see.
    otherwise: str = field(default="", repr=False)  # Said if no model can answer.
    quotes: tuple[str, ...] = field(default=(), repr=False)  # Words from the screen in `said`.


class SightTalk:
    def __init__(self, engine: ActionEngine, eyes: Eyes) -> None:
        self._engine, self._eyes = engine, eyes

    def request(self, text: str, policy: Policy) -> Request | None:
        found = understand_look(text, policy, saw_something=self._eyes.last is not None)
        # Later the user's own words are the question about the picture.
        if found is not None and found.kind in LOOKS:
            return Request(found.kind, params={"question": text})
        return found

    def see(
        self,
        request: Request,
        language: Language,
        *,
        spoken: bool,
        is_cancelled: Callable[[], bool],
    ) -> Seen:
        if request.kind == "person":
            return Seen(say("vision_no_person", language))
        if request.kind == "forget_look":
            return Seen(say("vision_forgotten" if self._eyes.forget() else "vision_nothing",
                            language))  # fmt: skip
        try:
            if request.kind == "again":
                look = self._eyes.last
                if look is None:
                    return Seen(say("vision_nothing", language))
                return self._explain(look, request, "", language, spoken, is_cancelled)
            action = {"copied": "screen.copied", "parts": "screen.parts"}.get(
                request.kind, "screen.read"
            )
            question = request.params.get("question", "")
            params = {} if action != "screen.read" else _which(question)
            proposal = self._engine.propose(action, params)
            if proposal.needs_approval:  # The user wants a yes before everything.
                return Seen(say("vision_ask_first", language, note=f"sam pc do {action}"))
            result = self._engine.run(proposal, is_cancelled=is_cancelled)
        except CancelledError:
            return Seen("")
        except PCControlError as exc:
            name = "pc_no_permission" if isinstance(exc, NotAllowedError) else "pc_failed"
            return Seen(say(name, language, note=str(exc)))
        if not result.ok:
            return Seen(say("pc_failed", language, note=result.message))
        look = self._eyes.last
        if request.kind == "parts" or look is None:
            return Seen(result.message)
        said = say("vision_looked", language, note=say(_place(look), language))
        if request.kind == "trouble":
            return self._trouble(look, said, language, spoken)
        return self._explain(look, request, said, language, spoken, is_cancelled)

    def _explain(
        self, look: Look, request: Request, said: str, language: Language, spoken: bool,
        is_cancelled: Callable[[], bool],
    ) -> Seen:  # fmt: skip
        text = look.text
        picture = b""
        # Text is enough for most questions. The big model only comes if it is not.
        if look.picture is not None and self._eyes.can_describe() and (
            request.kind in ("again", "copied") or len(text) < _LITTLE_TEXT
        ):  # fmt: skip
            picture = self._eyes.for_model(look.picture, is_cancelled)
        if not text and not picture:
            return Seen(f"{said} {say('vision_no_text', language)}".strip())
        shown = text[:_MAX_SPOKEN] if spoken else text
        task = (
            f"The user asks about {look.source}: “{request.params.get('question', '')[:400]}” "
            "Answer that, in at most four sentences." + _RULES
        )
        return Seen(said, task, _with_troubles(look), picture, shown)

    def _trouble(self, look: Look, said: str, language: Language, spoken: bool) -> Seen:
        troubles = look.troubles
        if not troubles:
            return Seen(f"{said} {say('vision_no_error', language)}")
        first = troubles[0]
        told = troubles[:1] if spoken else troubles
        known, quotes = report(told), tuple(trouble.quote for trouble in told)
        if first.meaning and language.name == "english":
            answer = f"{said} {_aloud(first)}" if spoken else f"{said}\n\n{known}"
            return Seen(answer, quotes=quotes)
        guess = "" if first.meaning else " " + say("vision_guess", language)
        seen = say("vision_error", language, note=first.quote)
        task = (
            "This is an error from the user's screen, with what is known about it. Explain in "
            "simple words what it means and what the user can try, in at most five sentences. "
            "Only repeat steps that change nothing important, and never tell them to turn off "
            "security software." + ("" if first.meaning else " Say that you are not sure.")
        )
        return Seen(f"{said} {seen}{guess}", task, f"{known}\n\nAll text:\n{look.text}", b"",
                    known, quotes)  # fmt: skip


def _which(question: str) -> dict[str, str]:
    """Words such as "whole" ask for every window, else it is the front one."""
    words = question.casefold().split()
    whole = {"whole", "entire", "full", "everything", "poori", "puri", "पूरी", "सब"}
    return {"window": "screen"} if whole & set(words) else {}


def _place(look: Look) -> str:
    if look.source == "the whole screen":
        return "vision_screen"
    if look.source == "the copied picture":
        return "vision_copied"
    return "vision_window"


def _with_troubles(look: Look) -> str:
    known = report(look.troubles[:2])
    return f"{look.text}\n\n[Known about errors in it]\n{known}" if known else look.text


def _aloud(trouble: Trouble) -> str:
    steps = " ".join(trouble.steps[:2])
    return f"I see this error: {trouble.quote}. It means: {trouble.meaning} {steps}".strip()
