"""Voice error types. Messages never contain spoken text or audio."""

from __future__ import annotations

from sam.core.errors import SamError


class VoiceError(SamError):
    """Base error for expected voice failures."""


class AudioDeviceError(VoiceError):
    """Raised when a microphone or speaker is missing, busy, blocked, or disconnected."""


class VoiceBackendError(VoiceError):
    """Raised when a speech engine is not installed or fails while running."""


class VoiceModelMissingError(VoiceError):
    """Raised when model files are not on disk. SAM never downloads them itself."""


class VoiceInputError(VoiceError):
    """Raised for unusable audio or text."""


class VoiceBusyError(VoiceError):
    """Raised when another voice operation is still running."""


class VoiceMemoryError(VoiceError):
    """Raised when there is too little free RAM to load a model safely."""
