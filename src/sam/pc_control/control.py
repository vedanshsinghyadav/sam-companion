"""Puts PC control together, and connects it to the conversation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from sam.conversation.phrases import say
from sam.core.language import Language
from sam.pc_control import apps, browser, commands, development, documents, files, system, windows
from sam.pc_control.engine import ActionEngine, Proposal
from sam.pc_control.errors import ApprovalError, NotAllowedError, PCControlError
from sam.pc_control.model import Action, Plan, Result, Risk, Status
from sam.pc_control.policy import Policy
from sam.pc_control.requests import (
    Request,
    allow_command,
    request_among_talk,
    several_apps,
    understand_request,
    unknown_app,
)
from sam.pc_control.workflows import WorkflowPlan, WorkflowRunner

_UNDO_HINT = " You can undo this with"
_ACTIONS = {
    "open": "apps.open", "close": "apps.close", "switch": "apps.switch", "sort": "files.organize",
    "undo": "files.undo", "site": "browser.show",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Pending:
    """What waits for a yes in one conversation."""

    kind: str
    name: str
    plan: Proposal | WorkflowPlan

    @property
    def needs_yes(self) -> bool:
        """False only for opening an app, if the user's settings allow that without a question."""
        return self.kind != "open" or self.plan.needs_approval


class PCControl:
    """Everything SAM can do on the PC. Creating it starts and reads nothing."""

    def __init__(
        self, policy: Callable[[], Policy], data_dir: Path, *, headless_browser: bool = False
    ) -> None:
        self.catalog = apps.AppCatalog()
        self.browser = browser.BrowserHost(headless=headless_browser)
        simple = (*system.ACTIONS, *files.ACTIONS, *documents.ACTIONS, *development.ACTIONS,
                  *commands.ACTIONS)  # fmt: skip
        actions: list[Action] = [action() for action in simple]
        actions += [action(self.catalog) for action in apps.ACTIONS]
        actions += [action(self.browser) for action in browser.ACTIONS]
        self.engine = ActionEngine(actions, policy, data_dir, is_admin=windows.is_admin)
        self.workflows = WorkflowRunner(self.engine)

    def close(self) -> None:
        self.engine.revoke_all()
        self.browser.close()

    # Conversation

    def is_on(self) -> bool:
        return self.engine.policy().enabled

    def request(self, text: str) -> Request | None:
        """Find a request in the user's words. Looks only at the settings, so it is quick.

        While PC control is off, only a clear "open Notepad" gets an answer about that. A
        question such as "why is my laptop slow" is then normal talk.
        """
        policy = self.engine.policy()
        understand = partial(
            understand_request,
            apps=policy.apps,
            sites=policy.sites,
            workflows=self.workflows.known() if policy.enabled else (),
            aliases=apps.ALIASES,
            any_app=policy.opens_any_app,
        )
        found = understand(text)
        if found is None and policy.opens_any_app:
            found = self._open_several(text)
        found = found or request_among_talk(understand, text)
        if found is None and policy.enabled:
            freely = policy.opens_any_app
            if name := unknown_app(text, words=5 if freely else 3):
                return Request("open" if freely else "unknown", name)
        clear = ("open", "close", "site", "not_allowed", "permission")
        return found if policy.enabled or (found and found.kind in clear) else None

    def _open_several(self, text: str) -> Request | None:
        """Several apps in one sentence. Without one installed app among them it is just talk."""
        names: dict[str, None] = {}
        installed = False
        for name in several_apps(text):
            try:
                names[self.catalog.find(name).name] = None
                installed = True
            except (PCControlError, OSError):
                names[name] = None  # Opening it will say what is wrong.
        if not installed:
            return None
        first, *more = (Request("open", name) for name in names)
        return Request("open", first.name, more=tuple(more))

    def ask(
        self, request: Request, language: Language, *, spoken: bool
    ) -> tuple[str, Pending | None]:
        """Scan, and return what to say. With a `Pending` it is a question about exactly that.

        If the pending action needs no yes, the caller does it at once instead of asking.
        """
        if request.kind == "permission":  # Only the user's own typed command changes these.
            if request.name == "sam pc on" and self.is_on():
                return say("pc_is_on", language), None
            return say("pc_permission", language, note=request.name), None
        if not self.is_on():
            return say("pc_off", language), None
        if request.kind == "unknown":
            return say("pc_unknown", language, note=request.name), None
        if request.kind == "not_allowed":
            command = allow_command(request.name)
            return say("pc_not_allowed", language, note=request.name, command=command), None
        try:
            if request.kind == "health":
                return self._health(language), None
            plan: Proposal | WorkflowPlan
            if request.kind == "workflow":
                plan = self.workflows.propose(request.name, request.params)
            else:
                key = {"sort": "folder", "undo": "id", "site": "url"}.get(request.kind, "name")
                value = request.name or "last"
                plan = self.engine.propose(_ACTIONS[request.kind], {key: value})
        except PCControlError as exc:
            return self._problem(exc, language), None
        risk = plan.risk if isinstance(plan, WorkflowPlan) else plan.plan.risk
        if spoken and risk > Risk.LOW:
            return say("pc_type_it", language), None
        pending = Pending(request.kind, request.name, plan)
        return self.question(pending, language, spoken=spoken), pending

    def question(self, pending: Pending, language: Language, *, spoken: bool) -> str:
        """Typed: the whole plan. Spoken: only small actions get here, so one sentence is all."""
        if not spoken:
            report = (pending.plan if isinstance(pending.plan, WorkflowPlan)
                      else pending.plan.plan).report()  # fmt: skip
            return f"{report}\n\n{say('pc_ask', language)}"
        plan = pending.plan
        name = ", ".join(step.plan.description for step in plan.steps) if isinstance(
            plan, WorkflowPlan) else plan.plan.target  # fmt: skip
        return say(f"pc_ask_{pending.kind}", language, note=name)

    def do(
        self,
        pending: Pending,
        language: Language,
        *,
        spoken: bool,
        is_cancelled: Callable[[], bool],
    ) -> str:
        """Call this only after a yes, or if `pending` needs none. Returns what to say."""
        channel, plan = "voice" if spoken else "typed", pending.plan
        try:
            if isinstance(plan, WorkflowPlan):
                codes = self.workflows.approve(plan, channel=channel)
                outcome = self.workflows.run(plan, codes, is_cancelled=is_cancelled)
                return _without_hint(outcome.message)
            code = self.engine.approve(plan, channel=channel) if plan.needs_approval else ""
            result = self.engine.run(plan, code, is_cancelled=is_cancelled)
        except PCControlError as exc:
            return self._problem(exc, language)
        return self._tell(pending, result, plan.plan, language)

    def decline(self, pending: Pending) -> None:
        if isinstance(pending.plan, WorkflowPlan):
            self.workflows.decline(pending.plan)
        else:
            self.engine.decline(pending.plan)

    def _tell(self, pending: Pending, result: Result, plan: Plan, language: Language) -> str:
        if result.status in (Status.DONE, Status.UNCHECKED) and pending.kind in (
            "open", "close", "switch", "site"
        ):  # fmt: skip
            name = f"pc_done_{'open' if pending.kind == 'site' else pending.kind}"
            if result.status == Status.UNCHECKED:
                name = "pc_unchecked"
            return say(name, language, note=plan.target)
        if result.ok:
            return _without_hint(result.message)
        return say("pc_failed", language, note=_without_hint(result.message))

    @staticmethod
    def _problem(exc: PCControlError, language: Language) -> str:
        if isinstance(exc, ApprovalError):
            return say("pc_again", language, note=str(exc))
        name = "pc_no_permission" if isinstance(exc, NotAllowedError) else "pc_failed"
        return say(name, language, note=str(exc))

    def _health(self, language: Language) -> str:
        proposal = self.engine.propose("system.health", {})
        if proposal.needs_approval:
            return say("pc_type_it", language)
        data: dict[str, Any] = self.engine.run(proposal).data
        disk = data["disks"][0] if data["disks"] else {"drive": "C:", "free_gb": 0}
        text = say(
            "pc_health", language, cpu=f"{data['cpu_percent']:.0f}",
            ram=f"{data['ram_used_percent']:.0f}", drive=disk["drive"][0],
            free=f"{disk['free_gb']:.0f}",
        )  # fmt: skip
        if language.name == "english":
            return " ".join([text, *data["advice"]])
        return text


def _without_hint(text: str) -> str:
    """Leave out the command for undoing, which nobody wants to hear read aloud."""
    before, found, after = text.partition(_UNDO_HINT)
    return before + (" Say 'undo that' to take it back." if found and after else "")
