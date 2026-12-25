"""The one gate for everything SAM does on the PC: scan, report, approve, execute, verify.

Rules enforced here, for every action:
- The user's permissions are read again before each step, so taking one back works at once.
- Every change needs a yes. Only opening apps can go without, if the user typed that setting.
- An approval belongs to one exact plan. It works once, for a short time.
- Right before acting, SAM looks again. If anything changed, the approval is void.
- What is approved by voice can only be small, because anybody in the room can say "yes".
- If the audit log cannot be written, nothing is done.
- With administrator rights SAM only looks.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from sam.memory.errors import MemoryBusyError
from sam.memory.manager import AdvisoryFileLock
from sam.pc_control.audit import AuditLog
from sam.pc_control.errors import (
    ApprovalError,
    BlockedError,
    CancelledError,
    NotAllowedError,
    PCBusyError,
    PCControlError,
    PlanChangedError,
    UncertainError,
)
from sam.pc_control.model import Action, Context, Done, Plan, Result, Risk, Status
from sam.pc_control.policy import Policy

logger = logging.getLogger("sam.pc")
CHANNELS = ("typed", "voice")


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    plan: Plan
    needs_approval: bool


@dataclass(frozen=True, slots=True)
class _Approval:
    proposal: str
    digest: str
    until: float
    channel: str


class ActionEngine:
    def __init__(
        self,
        actions: Iterable[Action],
        policy: Callable[[], Policy],
        data_dir: Path,
        *,
        is_admin: Callable[[], bool] = lambda: False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.actions = {action.id: action for action in actions}
        self.policy = policy
        self.audit = AuditLog(data_dir / "audit.jsonl")
        self._data_dir = data_dir
        self._is_admin = is_admin
        self._clock = clock
        self._lock = threading.Lock()
        self._approvals: dict[str, _Approval] = {}

    # Scan and report

    def propose(self, action_id: str, params: Mapping[str, str]) -> Proposal:
        """Look at what the action would do. Changes nothing except the audit log."""
        proposal_id = uuid.uuid4().hex[:12]
        action = self.actions.get(action_id)
        if action is None:
            raise PCControlError(f"There is no action {action_id[:60]!r}. See: sam pc actions")
        try:
            plan = self._scan(action, params, self._context(lambda: False))
        except PCControlError as exc:
            blocked = isinstance(exc, (BlockedError, NotAllowedError))
            if blocked:
                self.audit.write(
                    id=proposal_id, event="refused", action=action.id,
                    permission=action.permission, approval="none", result=exc.for_log,
                )  # fmt: skip
            raise
        needs = self.policy().needs_yes(plan.action, plan.risk)
        if needs:
            self._log(proposal_id, plan, "proposed", approval="waiting")
        return Proposal(proposal_id, plan, needs)

    def _context(self, is_cancelled: Callable[[], bool]) -> Context:
        return Context(self.policy(), self._data_dir, is_cancelled)

    def _scan(self, action: Action, params: Mapping[str, str], ctx: Context) -> Plan:
        ctx.policy.require(action.permission)
        try:
            plan = action.scan(ctx, action.clean(params))
        except OSError as exc:
            raise PCControlError(_explain(exc)) from exc
        if plan.risk > Risk.READ and self._is_admin():
            raise BlockedError(
                "SAM runs with administrator rights right now. Please start it normally."
            )
        return plan

    # Approve

    def approve(self, proposal: Proposal, *, channel: str) -> str:
        """Call this only after the user said yes to `proposal.plan`. Returns a one-time code."""
        if channel not in CHANNELS:
            raise ApprovalError("Unknown way of approval.")
        if channel == "voice" and proposal.plan.risk > Risk.LOW:
            self._log(proposal.id, proposal.plan, "refused", approval="voice is not enough")
            raise ApprovalError("This needs a typed yes. Please ask for it in sam chat.")
        self._log(proposal.id, proposal.plan, "approved", approval=channel)
        code = secrets.token_urlsafe(24)
        until = self._clock() + self.policy().approval_s
        with self._lock:
            now = self._clock()
            self._approvals = {k: a for k, a in self._approvals.items() if a.until > now}
            self._approvals[_key(code)] = _Approval(
                proposal.id, proposal.plan.digest, until, channel
            )
        return code

    def decline(self, proposal: Proposal) -> None:
        self.discard(proposal)
        self._log(proposal.id, proposal.plan, "declined", approval="no")

    def discard(self, proposal: Proposal) -> None:
        """Forget an approval that is no longer needed."""
        with self._lock:
            self._approvals = {
                k: a for k, a in self._approvals.items() if a.proposal != proposal.id
            }

    def revoke_all(self) -> None:
        """Forget every approval that was not used yet."""
        with self._lock:
            self._approvals.clear()

    # Execute and verify

    def run(
        self,
        proposal: Proposal,
        code: str = "",
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
    ) -> Result:
        """Do exactly what was proposed, once, and check the result."""
        plan = proposal.plan
        approval = self._take(proposal, code)
        if plan.risk == Risk.READ:
            return self._act(proposal, approval, is_cancelled)
        lock = AdvisoryFileLock(self._data_dir / "action.lock", timeout_s=0.5)
        try:
            lock.acquire()
        except (MemoryBusyError, OSError):
            raise PCBusyError("I'm still busy with another action.") from None
        try:
            return self._act(proposal, approval, is_cancelled)
        finally:
            lock.release()

    def _take(self, proposal: Proposal, code: str) -> str:
        """Use up the approval. Returns how it was given."""
        with self._lock:
            found = self._approvals.pop(_key(code), None) if code else None
        needed = self.policy().needs_yes(proposal.plan.action, proposal.plan.risk)
        problem = ""
        if found is None:
            problem = "There is no approval for this." if needed else ""
        elif (found.proposal, found.digest) != (proposal.id, proposal.plan.digest):
            problem = "The approval belongs to another plan."
        elif self._clock() >= found.until:
            problem = "The approval has expired. Please ask again."
        if problem:
            self._log(proposal.id, proposal.plan, "refused", approval="invalid", result=problem)
            raise ApprovalError(problem)
        if found is not None:
            return found.channel
        return "not needed" if proposal.plan.risk == Risk.READ else "allowed by the settings"

    def _act(
        self, proposal: Proposal, approval: str, is_cancelled: Callable[[], bool]
    ) -> Result:
        action, plan = self.actions[proposal.plan.action], proposal.plan
        ctx = self._context(is_cancelled)
        try:
            ctx.check_cancelled()
            now = self._scan(action, plan.params, ctx)
            # Looking may give new results, unless the user said yes to exactly this look. A look
            # that became a change needs a yes.
            bound = max(plan.risk, now.risk) > Risk.READ or approval in CHANNELS
            if bound and now.digest != plan.digest:
                raise PlanChangedError("Something changed since I looked, so I did nothing.")
        except PCControlError as exc:
            self._log(proposal.id, plan, "refused", approval=approval, result=exc.for_log)
            raise
        plan = now  # The log names what is really looked at.
        self._log(proposal.id, plan, "started", approval=approval)
        started = self._clock()
        result = self._execute(action, now, ctx)
        try:
            self._log(
                proposal.id, plan, "finished", approval=approval, result=result.status.value,
                verification=result.verification, seconds=round(self._clock() - started, 2),
            )  # fmt: skip
        except PCControlError:  # It has happened already, so say what is true.
            result = replace(
                result, verification=f"{result.verification}; the log could not be written"
            )
        return result

    def _execute(self, action: Action, plan: Plan, ctx: Context) -> Result:
        try:
            done = action.execute(ctx, plan)
        except CancelledError as exc:
            return Result(Status.CANCELLED, str(exc), "stopped before the end")
        except UncertainError as exc:
            return Result(Status.UNCERTAIN, str(exc), "the result is not known")
        except PCControlError as exc:
            return Result(Status.FAILED, str(exc), "not done")
        except OSError as exc:
            return Result(Status.FAILED, _explain(exc), "it ended with an error")
        except Exception as exc:  # A bug. Its text may repeat private content.
            logger.warning("Action %s failed (%s).", action.id, type(exc).__name__)
            return Result(
                Status.UNCERTAIN, f"Something went wrong ({type(exc).__name__}).", "not checked"
            )
        return self._verify(action, plan, ctx, done)

    @staticmethod
    def _verify(action: Action, plan: Plan, ctx: Context, done: Done) -> Result:
        if not done.complete:
            return Result(Status.PARTIAL, done.message, "only a part was done", done.data)
        try:
            check = action.verify(ctx, plan, done)
        except (OSError, PCControlError) as exc:
            return Result(
                Status.UNCERTAIN, done.message, f"could not be checked: "
                f"{exc.for_log if isinstance(exc, PCControlError) else type(exc).__name__}",
                done.data,
            )
        if check.ok is None:
            return Result(Status.UNCHECKED, done.message, check.detail, done.data)
        if not check.ok:
            message = check.detail or "I tried, but it did not work."
            return Result(Status.FAILED, message, "checked: it did not work", done.data)
        return Result(Status.DONE, done.message, check.detail or "checked", done.data)

    def _log(self, proposal_id: str, plan: Plan, event: str, **more: object) -> None:
        self.audit.write(
            id=proposal_id, event=event, action=plan.action, description=plan.description,
            target=plan.target, risk=plan.risk.label, permission=plan.permission,
            changes=len(plan.changes), plan=plan.digest[:16], **more,
        )  # fmt: skip


def _key(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _explain(exc: OSError) -> str:
    if isinstance(exc, PermissionError):
        return "Windows does not allow that, or another program is using it."
    if isinstance(exc, FileNotFoundError):
        return "It is not there."
    if isinstance(exc, FileExistsError):
        return "Something with this name is already there. I never overwrite."
    return f"Windows reported a problem: {exc.strerror or type(exc).__name__}."
