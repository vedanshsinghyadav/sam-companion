"""Conversation errors. Messages are safe to show and never repeat what the user said."""

from __future__ import annotations

from sam.core.errors import SamError


class ConversationError(SamError):
    """Base error for the conversation engine."""


class ConversationInputError(ConversationError):
    """The message is empty, too long, or not text."""


class ModelError(ConversationError):
    """The language model failed."""


class ModelUnavailableError(ModelError):
    """The language model cannot be used right now; another one may be tried."""


class ModelTimeoutError(ModelError):
    """The language model did not answer in time."""
