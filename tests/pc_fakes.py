"""A PC control with its own folder, whose permissions a test can change at any moment."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from sam.pc_control.control import PCControl
from sam.pc_control.engine import Proposal
from sam.pc_control.model import Action, Check, Context, Done, Plan, Result, Risk
from sam.pc_control.policy import AREAS, Folder, Policy, Protected

SECRET = "PRIVATE_PC_WORDS"


class Desk:
    def __init__(self, tmp: Path, access: str = "write") -> None:
        self.data = tmp / "data"
        self.work = tmp / "work"
        self.work.mkdir()
        self.closed = tmp / "work" / "closed"
        self.policy = Policy(
            enabled=True,
            permissions=frozenset(AREAS),
            folders=(Folder(self.work, access),),
            protected=Protected(closed=(self.closed, self.data)),
        )
        self.pc = PCControl(lambda: self.policy, self.data, headless_browser=True)
        self.engine = self.pc.engine

    def allow(self, **changes: Any) -> None:
        self.policy = replace(self.policy, **changes)

    def add(self, action: Action) -> Action:
        self.engine.actions[action.id] = action
        return action

    def plan(self, action: str, **params: str) -> Proposal:
        return self.engine.propose(action, params)

    def do(self, action: str, **params: str) -> Result:
        """Propose, say yes, and run."""
        proposal = self.plan(action, **params)
        code = self.engine.approve(proposal, channel="typed") if proposal.needs_approval else ""
        return self.engine.run(proposal, code)

    def file(self, name: str, content: str | bytes = "x") -> Path:
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    @property
    def log(self) -> str:
        return self.engine.audit.path.read_text(encoding="utf-8")


class Probe(Action):
    """An action that only counts, and can be told how to behave."""

    id = "test.probe"
    permission = "files"
    about = "a test"
    params = {"x": "a value", "y": "optional: another value"}

    def __init__(self, risk: Risk = Risk.LOW) -> None:
        self.risk = risk
        self.state: Any = 1
        self.runs = 0
        self.error: Exception | None = None
        self.check: Check | Exception = Check(True, "looked again")
        self.complete = True

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Probe", "target", self.risk, changes=(params["x"],),
                         state=self.state)  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        self.runs += 1
        if self.error is not None:
            raise self.error
        return Done("It ran.", complete=self.complete)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        if isinstance(self.check, Exception):
            raise self.check
        return self.check
