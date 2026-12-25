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
from sam.vision.actions import WHOLE_SCREEN
from sam.vision.eyes import Eyes, Look
from sam.vision.requests import understand_look, wants_whole_screen
from sam.vision.troubles import Trouble, report

LOOKS = ("look", "trouble", "copied", "again", "parts", "person", "forget_look", "unsure")
_MAX_SPOKEN = 300
_LITTLE_TEXT = 40
_KNOWN = (
    "You have just looked at {source} for the user, so you know what is there: all the text that "
    "was found stands between the lines. Never say that you can't see it. "
)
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
        if request.kind == "unsure":
            return Seen(say("vision_unsure", language))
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
            whole = action == "screen.read" and wants_whole_screen(question)
            params = {"window": WHOLE_SCREEN} if whole else {}
            proposal = self._engine.propose(action, params)
            if proposal.needs_approval:  # The user wants a yes before everything.
                return Seen(say("vision_ask_first", language, note=f"sam pc do {action}"))
            result = self._engine.run(proposal, is_cancelled=is_cancelled)
        except CancelledError:
            return Seen("")
        except PCControlError as exc:
            name = "pc_no_permission" if isinstance(exc, NotAllowedError) else "pc_failed"
            return Seen(note := say(name, language, note=str(exc)), quotes=(note,))
        if not result.ok:
            return Seen(note := say("pc_failed", language, note=result.message), quotes=(note,))
        look = self._eyes.last
        if request.kind == "parts" or look is None:
            return Seen(result.message, quotes=(result.message,))  # Names from the window.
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
            try:
                picture = self._eyes.for_model(look.picture, is_cancelled)
            except CancelledError:
                return Seen("")
            except PCControlError as exc:  # What was read is still good.
                if not text:
                    return Seen(f"{said} {say('pc_failed', language, note=str(exc))}".strip())
        if not text and not picture:
            return Seen(f"{said} {say('vision_no_text', language)}".strip())
        shown = text[:_MAX_SPOKEN].strip() if spoken else text
        task = (
            _KNOWN.format(source=_kind_of(look))
            + f"The user asks: “{request.params.get('question', '')[:400]}” "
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
        guess = "" if first.meaning else say("vision_guess", language)
        seen = say("vision_error", language, note=first.quote)
        task = (
            _KNOWN.format(source=_kind_of(look))
            + "There is an error, and first stands what is known about it. Explain in "
            "simple words what it means and what the user can try, in at most five sentences. "
            "Only repeat steps that change nothing important, and never tell them to turn off "
            "security software." + ("" if first.meaning else " Say that you are not sure.")
        )
        answer = f"{said} {seen}\n{guess}".rstrip()
        return Seen(answer, task, f"{known}\n\nAll text:\n{look.text}", b"", known, quotes)


def _is_file(look: Look) -> bool:
    return not look.source.startswith("the ")


def _kind_of(look: Look) -> str:
    """For the model's task. The name of a file is somebody else's text, so it is not in there."""
    return "a document" if _is_file(look) else look.source


def _place(look: Look) -> str:
    if look.source == "the whole screen":
        return "vision_screen"
    if look.source == "the copied picture":
        return "vision_copied"
    return "vision_window"


def _with_troubles(look: Look) -> str:
    known = report(look.troubles[:2])
    text = f"[Name of the file: {look.source}]\n{look.text}" if _is_file(look) else look.text
    return f"{text}\n\n[Known about errors in it]\n{known}" if known else text


def _aloud(trouble: Trouble) -> str:
    steps = " ".join(trouble.steps[:2])
    return f"I see this error: {trouble.quote}. It means: {trouble.meaning} {steps}".strip()
