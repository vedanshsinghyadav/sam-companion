"""Several actions in a row, approved together as one list.

The steps are fixed before the start, and each is one of the known actions. Every step is
scanned again right before it runs. The first step that does not clearly work ends the run.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sam.pc_control.engine import ActionEngine, Proposal
from sam.pc_control.errors import ApprovalError, NotAllowedError, PCControlError
from sam.pc_control.model import Result, Risk, Status

MAX_STEPS = 12
Steps = Sequence[tuple[str, Mapping[str, str]]]


@dataclass(frozen=True, slots=True)
class Workflow:
    name: str
    about: str
    params: Mapping[str, str]
    steps: Callable[[Mapping[str, str]], Steps]


BUILT_IN = (
    Workflow(
        "project check", "open a project in VS Code, inspect it, and run its tests",
        {"folder": "the project folder"},
        lambda p: [("development.inspect", p), ("development.open", p), ("development.test", p)],
    ),
    Workflow(
        "tidy folder", "look for duplicates in a folder, then sort its loose files",
        {"folder": "such as downloads"},
        lambda p: [("files.duplicates", p), ("files.organize", p)],
    ),
    Workflow(
        "document report", "write a report about the documents in a folder",
        {"folder": "folder with documents", "path": "full path of the new report"},
        lambda p: [("documents.report", p)],
    ),
    Workflow(
        "performance", "look at the hardware and the biggest programs, then give advice", {},
        lambda p: [("system.overview", {}), ("system.processes", {}), ("system.health", {})],
    ),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class WorkflowPlan:
    name: str
    steps: tuple[Proposal, ...]

    @property
    def risk(self) -> Risk:
        return max(step.plan.risk for step in self.steps)

    @property
    def needs_approval(self) -> bool:
        return any(step.needs_approval for step in self.steps)

    def report(self) -> str:
        parts = [f"Workflow: {self.name}, {len(self.steps)} steps"]
        for number, step in enumerate(self.steps, 1):
            ask = "" if step.plan.risk == Risk.READ else "   (needs your yes)"
            parts.append(f"\nStep {number}{ask}\n{step.plan.report()}")
        return "\n".join(parts)


@dataclass(slots=True)
class WorkflowResult:
    name: str
    results: list[tuple[str, Result]] = field(default_factory=list)
    not_done: list[str] = field(default_factory=list)
    reason: str = ""

    @property
    def ok(self) -> bool:
        return not self.not_done and all(result.ok for _, result in self.results)

    @property
    def message(self) -> str:
        done = sum(result.ok for _, result in self.results)
        total = len(self.results) + len(self.not_done)
        text = f"{done} of {total} steps are done."
        texts = [result.message for _, result in self.results]
        if self.reason:
            texts.append(f"I stopped: {self.reason}")
        return " ".join([text, *texts])

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "workflow": self.name,
            "steps": [{"step": name} | result.to_dict() for name, result in self.results],
            "not_done": self.not_done,
            "reason": self.reason,
        }


class WorkflowRunner:
    def __init__(self, engine: ActionEngine) -> None:
        self._engine = engine

    def known(self) -> dict[str, Workflow]:
        """The built-in workflows, and the ones from the user's settings."""
        found = {flow.name: flow for flow in BUILT_IN}
        for name, item in self._engine.policy().workflows.items():
            steps = [(s["action"], s.get("params", {})) for s in item["steps"]]
            found[name] = Workflow(name, item.get("about", ""), {}, lambda _p, s=steps: s)
        return found

    def propose(self, name: str, params: Mapping[str, str]) -> WorkflowPlan:
        """Scan every step. If one is not possible, nothing starts."""
        if not self._engine.policy().enabled:
            raise NotAllowedError("PC control is off. You can turn it on with: sam pc on")
        flow = self.known().get(" ".join(name.lower().replace("_", " ").split()))
        if flow is None:
            raise PCControlError(f"I know these workflows: {', '.join(self.known())}.")
        missing = [n for n in flow.params if not params.get(n, "").strip()]
        extra = sorted(set(params) - set(flow.params))
        if missing or extra:
            raise PCControlError(
                f"'{flow.name}' takes: {', '.join(flow.params) or 'nothing'}."
            )
        steps = flow.steps(params)
        if not 0 < len(steps) <= MAX_STEPS:
            raise PCControlError(f"A workflow has 1 to {MAX_STEPS} steps.")
        return WorkflowPlan(flow.name, tuple(self._engine.propose(a, p) for a, p in steps))

    def approve(self, plan: WorkflowPlan, *, channel: str) -> list[str]:
        """Call this only after the user said yes to the whole list."""
        if channel == "voice" and plan.risk > Risk.LOW:  # Before the first step is approved.
            raise ApprovalError("This needs a typed yes. Please ask for it in sam chat.")
        return [
            self._engine.approve(step, channel=channel) if step.needs_approval else ""
            for step in plan.steps
        ]

    def decline(self, plan: WorkflowPlan) -> None:
        for step in plan.steps:
            if step.needs_approval:
                self._engine.decline(step)

    def run(
        self,
        plan: WorkflowPlan,
        codes: Sequence[str] = (),
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        on_step: Callable[[int, Proposal], None] = lambda _n, _s: None,
    ) -> WorkflowResult:
        outcome = WorkflowResult(plan.name)
        codes = list(codes) or [""] * len(plan.steps)
        for number, (step, code) in enumerate(zip(plan.steps, codes, strict=True), 1):
            name = step.plan.description
            if is_cancelled() and not outcome.reason:
                outcome.reason = "you asked me to."
            if outcome.reason:
                self._engine.discard(step)
                outcome.not_done.append(name)
                continue
            on_step(number, step)
            try:
                result = self._engine.run(step, code, is_cancelled=is_cancelled)
            except PCControlError as exc:
                outcome.not_done.append(name)
                outcome.reason = str(exc)
                continue
            outcome.results.append((name, result))
            if not result.ok:
                outcome.reason = f"step {number} ended as '{result.status.value}'."
                if result.status == Status.UNCERTAIN:
                    outcome.reason += " Please look before you try it again."
        return outcome
