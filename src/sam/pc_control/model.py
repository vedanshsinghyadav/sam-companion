"""What an action is: a plan the user can read, and a result that was checked."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sam.pc_control.errors import CancelledError, PCControlError

if TYPE_CHECKING:
    from sam.pc_control.policy import Policy


class Risk(IntEnum):
    """What is destructive or prohibited has no level here: it is refused while scanning."""

    READ = 0  # Looks, changes nothing.
    LOW = 1  # Small and easy to undo.
    SENSITIVE = 2  # Many things at once, runs programs, or is hard to undo.

    @property
    def label(self) -> str:
        return ("read-only", "low risk", "sensitive")[self]


class Status(Enum):
    DONE = "done"  # Happened, and was checked.
    UNCHECKED = "unchecked"  # Was handed over; SAM cannot see the result.
    PARTIAL = "partial"
    FAILED = "failed"
    UNCERTAIN = "uncertain"  # It may have happened. Never repeated by itself.
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class Plan:
    """Everything the user approves. Any change of it changes `digest`."""

    action: str
    description: str
    target: str  # Goes into the audit log, so it holds no private content.
    permission: str
    risk: Risk
    params: Mapping[str, str] = field(repr=False)
    changes: tuple[str, ...] = field(default=(), repr=False)
    state: Any = field(default=None, repr=False)  # JSON data: what the target looks like now.
    undo: str = ""
    warnings: tuple[str, ...] = ()

    @property
    def digest(self) -> str:
        content = [
            self.action, self.description, self.target, self.permission, int(self.risk),
            dict(self.params), self.changes, self.state, self.undo, self.warnings,
        ]  # fmt: skip
        text = json.dumps(content, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()

    def report(self) -> str:
        """Say in plain words what would happen.

        Names of files and texts of websites are part of it. They must not be able to add lines
        or control the terminal, so signs that cannot be seen are replaced.
        """
        lines = [
            f"Action:  {self.description}",
            f"Target:  {self.target}",
            f"Risk:    {self.risk.label}   (permission: {self.permission})",
        ]
        if self.changes:
            lines += ["Changes:", *(f"  - {change}" for change in self.changes)]
        if self.risk > Risk.READ:
            lines.append(f"Undo:    {self.undo or 'cannot be undone by SAM'}")
        lines += [f"Warning: {warning}" for warning in self.warnings]
        return "\n".join("".join(c if c.isprintable() else "?" for c in line) for line in lines)


@dataclass(slots=True)
class Done:
    """What an action says about itself, before it is checked."""

    message: str
    data: Any = None
    complete: bool = True


@dataclass(frozen=True, slots=True)
class Check:
    """`ok` is None if SAM cannot see whether it worked."""

    ok: bool | None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Result:
    status: Status
    message: str = field(repr=False)
    verification: str = ""
    data: Any = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.status in (Status.DONE, Status.UNCHECKED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status.value,
            "message": self.message,
            "verification": self.verification,
            "data": self.data,
        }


@dataclass(slots=True)
class Context:
    """What an action may use while it runs."""

    policy: Policy
    data_dir: Path  # SAM's own folder for undo notes and backups.
    is_cancelled: Callable[[], bool] = lambda: False

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise CancelledError("Stopped, as you asked.")


class Action:
    """One thing SAM can do. `scan` must not change anything.

    A parameter whose help text begins with "optional" may be left out.
    """

    id = ""
    permission = ""
    about = ""
    params: Mapping[str, str] = {}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        raise NotImplementedError

    def execute(self, ctx: Context, plan: Plan) -> Done:
        raise NotImplementedError

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        """Look at the real result. Reading needs no check."""
        return Check(True)

    def plan(
        self,
        params: Mapping[str, str],
        description: str,
        target: str,
        risk: Risk = Risk.READ,
        **more: Any,
    ) -> Plan:
        return Plan(self.id, description, target, self.permission, risk, dict(params), **more)

    def clean(self, params: Mapping[str, str]) -> dict[str, str]:
        """Check the names of the parameters, and that none is missing."""
        unknown = sorted(set(params) - set(self.params))
        if unknown:
            raise PCControlError(
                f"{self.id} does not know {unknown[0]!r}. It takes: "
                f"{', '.join(self.params) or 'nothing'}."
            )
        cleaned = {}
        for name, about in self.params.items():
            value = params.get(name, "")
            if not isinstance(value, str) or "\0" in value:
                raise PCControlError(f"{name} must be text.")
            if value.strip():
                cleaned[name] = value
            elif not about.startswith("optional"):
                raise PCControlError(f"{self.id} needs {name}: {about}.")
        return cleaned
