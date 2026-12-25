"""Errors of PC control. Their messages are shown to the user, so they hold no secrets."""

from __future__ import annotations

from sam.core.errors import SamError


class PCControlError(SamError):
    """An action could not be done.

    `log` stands in the audit log instead, if the message repeats what is on the screen.
    """

    def __init__(self, message: str = "", *, log: str = "") -> None:
        super().__init__(message)
        self.for_log = log or message


class NotAllowedError(PCControlError):
    """The user has not given this permission."""


class BlockedError(PCControlError):
    """SAM never does this, whatever the permissions are."""


class ApprovalError(PCControlError):
    """There is no valid approval for exactly this plan."""


class PlanChangedError(ApprovalError):
    """What the user approved is no longer what would happen."""


class PCBusyError(PCControlError):
    """Another action is running."""


class CancelledError(PCControlError):
    """The user stopped the action."""


class UncertainError(PCControlError):
    """It is not known whether the action happened, so it must not be repeated by itself."""
