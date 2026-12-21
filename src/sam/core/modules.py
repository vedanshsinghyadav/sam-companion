"""Safe local module registry and extension interface for SAM V1."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from sam.core.errors import ModuleRegistryError

SAM_MODULE_API_VERSION = 1
_MODULE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_VALID_STATUSES = frozenset({"enabled", "disabled", "error", "incompatible"})


@runtime_checkable
class SamModule(Protocol):
    """Documented extension interface for compatible SAM modules."""

    module_id: str
    name: str
    version: str
    api_version: int
    description: str

    def health_check(self) -> dict[str, object]:
        """Return a read-only status mapping for diagnostics."""
        ...


@dataclass(slots=True)
class ModuleRecord:
    """Tracked state for a registered local module."""

    module_id: str
    name: str
    version: str
    api_version: int
    description: str
    trusted_builtin: bool = True
    enabled: bool = True
    status: str = "enabled"
    last_error: str | None = None
    instance: SamModule | None = field(default=None, repr=False)

    def to_summary(self) -> dict[str, object]:
        return {
            "module_id": self.module_id,
            "name": self.name,
            "version": self.version,
            "api_version": self.api_version,
            "description": self.description,
            "trusted_builtin": self.trusted_builtin,
            "enabled": self.enabled,
            "status": self.status,
            "last_error": self.last_error,
        }


class BuiltinModule:
    """Lightweight descriptor for V1 built-in modules."""

    def __init__(
        self,
        *,
        module_id: str,
        name: str,
        version: str,
        description: str,
        api_version: int = SAM_MODULE_API_VERSION,
        health_fn: object | None = None,
    ) -> None:
        self.module_id = module_id
        self.name = name
        self.version = version
        self.api_version = api_version
        self.description = description
        self._health_fn = health_fn

    def health_check(self) -> dict[str, object]:
        if callable(self._health_fn):
            result = self._health_fn()
            if isinstance(result, dict):
                return result
        return {"ok": True, "module": self.module_id}


class ModuleRegistry:
    """Registers, validates, enables, disables, and checks local SAM modules.

    Security rule for V1: untrusted / external modules are NEVER executed automatically.
    """

    def __init__(self, *, supported_api_version: int = SAM_MODULE_API_VERSION) -> None:
        self.supported_api_version = supported_api_version
        self._records: dict[str, ModuleRecord] = {}

    def register(
        self,
        module: object,
        *,
        trusted_builtin: bool = True,
        enabled: bool = True,
    ) -> ModuleRecord:
        """Validate and register a module descriptor without executing untrusted code."""
        if not trusted_builtin:
            raise ModuleRegistryError(
                "Untrusted or third-party module execution is disabled in V1."
            )

        required_attrs = ("module_id", "name", "version", "api_version", "description")
        missing = [attr for attr in required_attrs if not hasattr(module, attr)]
        if missing or not callable(getattr(module, "health_check", None)):
            raise ModuleRegistryError(
                f"Invalid module object: missing required attributes {missing or ['health_check']}."
            )

        module_id = module.module_id
        if not isinstance(module_id, str) or not _MODULE_ID_RE.match(module_id):
            raise ModuleRegistryError(f"Invalid module_id: {module_id!r}.")
        if module_id in self._records:
            raise ModuleRegistryError(f"Module '{module_id}' is already registered.")

        name = str(module.name).strip()
        version = str(module.version).strip()
        description = str(module.description).strip()
        api_version = module.api_version

        if not name or not version:
            raise ModuleRegistryError(f"Module '{module_id}' must define non-empty name/version.")

        if isinstance(api_version, bool) or not isinstance(api_version, int):
            raise ModuleRegistryError(f"Module '{module_id}' api_version must be an integer.")

        if api_version != self.supported_api_version:
            record = ModuleRecord(
                module_id=module_id,
                name=name,
                version=version,
                api_version=api_version,
                description=description,
                trusted_builtin=trusted_builtin,
                enabled=False,
                status="incompatible",
                last_error=(
                    f"API version mismatch: module={api_version}, "
                    f"supported={self.supported_api_version}."
                ),
                instance=None,
            )
            self._records[module_id] = record
            return record

        status = "enabled" if enabled else "disabled"
        record = ModuleRecord(
            module_id=module_id,
            name=name,
            version=version,
            api_version=api_version,
            description=description,
            trusted_builtin=trusted_builtin,
            enabled=enabled,
            status=status,
            instance=module if isinstance(module, SamModule) else None,
        )
        self._records[module_id] = record
        return record

    def get(self, module_id: str) -> ModuleRecord:
        if module_id not in self._records:
            raise ModuleRegistryError(f"Module '{module_id}' is not registered.")
        return self._records[module_id]

    def set_enabled(self, module_id: str, enabled: bool) -> ModuleRecord:
        record = self.get(module_id)
        if record.status == "incompatible" and enabled:
            raise ModuleRegistryError(
                f"Cannot enable incompatible module '{module_id}': {record.last_error}"
            )
        record.enabled = enabled
        record.status = "enabled" if enabled else "disabled"
        return record

    def apply_config(self, module_config: dict[str, dict[str, bool]]) -> list[str]:
        """Apply enable/disable preferences from config, reporting unknown module IDs."""
        warnings: list[str] = []
        for module_id, cfg in module_config.items():
            if module_id not in self._records:
                warnings.append(f"Configured module '{module_id}' is missing or not installed.")
                continue
            desired = bool(cfg.get("enabled", True))
            try:
                self.set_enabled(module_id, desired)
            except ModuleRegistryError as exc:
                warnings.append(str(exc))
        return warnings

    def list_modules(self) -> list[dict[str, object]]:
        return [self._records[k].to_summary() for k in sorted(self._records)]

    def check_health(self) -> dict[str, dict[str, object]]:
        """Run isolated health checks on enabled modules without crashing SAM."""
        results: dict[str, dict[str, object]] = {}
        for module_id in sorted(self._records):
            record = self._records[module_id]
            if not record.enabled or record.instance is None:
                results[module_id] = {"ok": True, "status": record.status, "checked": False}
                continue
            try:
                payload = record.instance.health_check()
                results[module_id] = {"ok": bool(payload.get("ok", True)), "details": payload}
            except Exception as exc:
                record.status = "error"
                record.last_error = str(exc)
                results[module_id] = {"ok": False, "status": "error", "error": str(exc)}
        return results
