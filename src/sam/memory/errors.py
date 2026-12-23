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
