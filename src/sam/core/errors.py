"""Centralized exception hierarchy for SAM."""

from __future__ import annotations


class SamError(Exception):
    """Base error for all expected SAM failures."""


class ConfigError(SamError):
    """Raised when configuration cannot be loaded, validated, or written."""


class PathSafetyError(SamError):
    """Raised when a path escapes an allowed base directory."""


class PersonalityIntegrityError(SamError):
    """Raised when the immutable Personality Constitution is missing or altered."""


class ModuleRegistryError(SamError):
    """Raised when module registration or validation fails."""


class ResourceMonitorError(SamError):
    """Raised when reading system resource telemetry fails."""
