"""Memory subsystem exception hierarchy for SAM V3.

Placed in `sam.memory.errors` to avoid shadowing Python's built-in `MemoryError`
inside `sam.core`. Messages must never include plaintext memory or key material.
"""

from __future__ import annotations

from sam.core.errors import SamError


class MemoryError(SamError):  # noqa: A001 - intentional subsystem base class name
    """Base error for all SAM memory subsystem failures."""


class MemoryKeyError(MemoryError):
    """Raised when a key or key envelope is missing, invalid, corrupt, or refused."""


class MemoryEncryptionError(MemoryError):
    """Raised when encrypting memory content or vectors fails."""


class MemoryDecryptionError(MemoryError):
    """Raised when decrypting or authenticating ciphertext fails (fail closed)."""


class MemoryIntegrityError(MemoryError):
    """Raised when an HMAC integrity check fails."""


class MemoryDPAPIError(MemoryKeyError):
    """Raised when Windows DPAPI protection/unprotection fails or is unavailable."""


class MemoryValidationError(MemoryError):
    """Raised when memory input or metadata fails validation."""


class MemoryConsentError(MemoryError):
    """Raised when a memory operation lacks required user approval or consent."""


class MemoryNotFoundError(MemoryError):
    """Raised when a requested memory record does not exist."""


class MemoryDatabaseError(MemoryError):
    """Raised when SQLite memory storage fails, is corrupt, or cannot migrate safely."""


class MemoryBusyError(MemoryError):
    """Raised when the cross-process memory lock cannot be acquired within timeout."""


class MemoryRotationError(MemoryError):
    """Raised when crash-safe DEK rotation or recovery encounters an unsafe state."""


class MemoryBackupError(MemoryError):
    """Raised when encrypted backup creation, verification, or restore fails."""


class MemoryWipeError(MemoryError):
    """Raised when memory wipe validation, execution, or recovery fails safely."""
