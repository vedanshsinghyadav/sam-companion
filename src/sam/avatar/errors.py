"""Avatar errors. None of them may stop a conversation."""

from __future__ import annotations

from sam.core.errors import SamError


class AvatarError(SamError):
    """The avatar cannot be shown."""


class CharacterError(AvatarError):
    """A character file is missing, damaged, or not allowed."""
