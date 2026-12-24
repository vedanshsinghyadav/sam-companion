"""Dependency-aware, fault-isolated local module registry for SAM V2.

Extends V1's `ModuleRegistry` while remaining 100% backward compatible with V1
modules and configurations. Untrusted third-party code is NEVER auto-executed.
"""

from __future__ import annotations

import heapq
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from sam.core.errors import ModuleRegistryError, PathSafetyError
from sam.core.paths import resolve_safe_path

SAM_MODULE_API_VERSION = 1
_MODULE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_VALID_STATUSES = frozenset(
    {
        "enabled",
        "initialized",
        "disabled",
        "error",
        "incompatible",
        "blocked_dependency",
    }
)


def parse_semver(version: str) -> tuple[int, int, int] | None:
    """Parse a strict `MAJOR.MINOR.PATCH` string into a comparable 3-tuple."""
    if not isinstance(version, str):
        return None
    match = _SEMVER_RE.match(version.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


@dataclass(frozen=True, slots=True)
class DependencySpec:
    """Validated dependency declaration for a SAM module."""

    module_id: str
    min_version: str | None = None
    max_version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.module_id, str) or not _MODULE_ID_RE.match(self.module_id):
            raise ModuleRegistryError(f"Invalid dependency module_id: {self.module_id!r}.")
        if self.min_version is not None and parse_semver(self.min_version) is None:
            raise ModuleRegistryError(
                f"Invalid min_version '{self.min_version}' for dependency '{self.module_id}'."
            )
        if self.max_version is not None and parse_semver(self.max_version) is None:
            raise ModuleRegistryError(
                f"Invalid max_version '{self.max_version}' for dependency '{self.module_id}'."
            )
        if self.min_version is not None and self.max_version is not None:
            min_t = parse_semver(self.min_version)
            max_t = parse_semver(self.max_version)
            if min_t is not None and max_t is not None and min_t > max_t:
                raise ModuleRegistryError(
                    f"Dependency '{self.module_id}' has min_version > max_version."
                )

    def is_satisfied_by(self, version: str) -> tuple[bool, str | None]:
        """Check whether `version` satisfies this spec's bounds."""
        parsed = parse_semver(version)
        if parsed is None:
            return False, f"Version '{version}' is not valid SemVer (expected MAJOR.MINOR.PATCH)."
        if self.min_version is not None:
            min_t = parse_semver(self.min_version)
            if min_t is not None and parsed < min_t:
                return False, f"Version {version} is older than required >= {self.min_version}."
        if self.max_version is not None:
            max_t = parse_semver(self.max_version)
            if max_t is not None and parsed > max_t:
                return False, f"Version {version} exceeds allowed <= {self.max_version}."
        return True, None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "module_id": self.module_id,
            "min_version": self.min_version,
            "max_version": self.max_version,
        }


def _normalize_dependencies(raw: object, owner_id: str) -> tuple[DependencySpec, ...]:
    """Normalize string or DependencySpec dependency declarations safely."""
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise ModuleRegistryError(
            f"Module '{owner_id}' dependencies must be a list or tuple."
        )
    seen: set[str] = set()
    normalized: list[DependencySpec] = []
    for item in raw:
        if isinstance(item, DependencySpec):
            spec = item
        elif isinstance(item, str):
            spec = DependencySpec(module_id=item)
        else:
            raise ModuleRegistryError(
                f"Module '{owner_id}' has invalid dependency entry: {item!r}."
            )
        if spec.module_id == owner_id:
            raise ModuleRegistryError(f"Module '{owner_id}' cannot depend on itself.")
        if spec.module_id in seen:
            raise ModuleRegistryError(
                f"Module '{owner_id}' declares duplicate dependency '{spec.module_id}'."
            )
        seen.add(spec.module_id)
        normalized.append(spec)
    return tuple(normalized)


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
    """Tracked state and dependency metadata for a registered local module."""

    module_id: str
    name: str
    version: str
    api_version: int
    description: str
    dependencies: tuple[DependencySpec, ...] = ()
    trusted_builtin: bool = True
    enabled: bool = True
    initialized: bool = False
    init_failed: bool = False
    status: str = "enabled"
    last_error: str | None = None
    recovery_hint: str | None = None
    instance: SamModule | None = field(default=None, repr=False)

    def to_summary(self) -> dict[str, object]:
        return {
            "module_id": self.module_id,
            "name": self.name,
            "version": self.version,
            "api_version": self.api_version,
            "description": self.description,
            "dependencies": [d.to_dict() for d in self.dependencies],
            "trusted_builtin": self.trusted_builtin,
            "enabled": self.enabled,
            "initialized": self.initialized,
            "status": self.status,
            "last_error": self.last_error,
            "recovery_hint": self.recovery_hint,
        }


class BuiltinModule:
    """Lightweight descriptor for V1/V2 trusted built-in modules."""

    def __init__(
        self,
        *,
        module_id: str,
        name: str,
        version: str,
        description: str,
        api_version: int = SAM_MODULE_API_VERSION,
        dependencies: tuple[DependencySpec | str, ...] = (),
        module_path: Path | str | None = None,
        health_fn: Callable[[], dict[str, object]] | None = None,
        init_fn: Callable[[], None] | None = None,
        shutdown_fn: Callable[[], None] | None = None,
    ) -> None:
        self.module_id = module_id
        self.name = name
        self.version = version
        self.api_version = api_version
        self.description = description
        self.dependencies = dependencies
        self.module_path = module_path
        self._health_fn = health_fn
        self._init_fn = init_fn
        self._shutdown_fn = shutdown_fn

    def initialize(self) -> None:
        if callable(self._init_fn):
            self._init_fn()

    def shutdown(self) -> None:
        if callable(self._shutdown_fn):
            self._shutdown_fn()

    def health_check(self) -> dict[str, object]:
        if callable(self._health_fn):
            result = self._health_fn()
            if isinstance(result, dict):
                return result
        return {"ok": True, "module": self.module_id}


class ModuleRegistry:
    """Dependency-aware, fault-isolated local module registry.

    Security rule: untrusted or external modules are NEVER executed automatically.
    """

    def __init__(
        self,
        *,
        supported_api_version: int = SAM_MODULE_API_VERSION,
        allowed_base_dir: Path | None = None,
    ) -> None:
        self.supported_api_version = supported_api_version
        self.allowed_base_dir = allowed_base_dir
        self._records: dict[str, ModuleRecord] = {}
        self._init_order: list[str] = []

    def register(
        self,
        module: object,
        *,
        trusted_builtin: bool = True,
        enabled: bool = True,
    ) -> ModuleRecord:
        """Validate metadata, safe path, and dependencies without executing untrusted code."""
        if not trusted_builtin:
            raise ModuleRegistryError(
                "Untrusted or third-party module execution is disabled."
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

        # Validate optional module_path against allowed_base_dir (blocks traversal).
        raw_path = getattr(module, "module_path", None)
        if raw_path is not None and self.allowed_base_dir is not None:
            try:
                resolve_safe_path(self.allowed_base_dir, raw_path)
            except PathSafetyError as exc:
                raise ModuleRegistryError(
                    f"Module '{module_id}' has unsafe module_path: {exc}"
                ) from exc

        # Validate optional dependency declarations (backward compatible with V1).
        raw_deps = getattr(module, "dependencies", ())
        dependencies = _normalize_dependencies(raw_deps, module_id)

        if api_version != self.supported_api_version:
            record = ModuleRecord(
                module_id=module_id,
                name=name,
                version=version,
                api_version=api_version,
                description=description,
                dependencies=dependencies,
                trusted_builtin=trusted_builtin,
                enabled=False,
                status="incompatible",
                last_error=(
                    f"API version mismatch: module={api_version}, "
                    f"supported={self.supported_api_version}."
                ),
                recovery_hint=(
                    f"Update module '{module_id}' to api_version={self.supported_api_version} "
                    "or keep it disabled."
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
            dependencies=dependencies,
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

    def get_dependents(self, module_id: str, *, enabled_only: bool = False) -> list[str]:
        """Return sorted IDs of modules that directly depend on `module_id`."""
        dependents: list[str] = []
        for other_id, rec in self._records.items():
            if enabled_only and not rec.enabled:
                continue
            if any(dep.module_id == module_id for dep in rec.dependencies):
                dependents.append(other_id)
        return sorted(dependents)

    def _find_cycles(self, node_ids: set[str]) -> list[list[str]]:
        """Detect circular dependency paths using DFS 3-color traversal."""
        color: dict[str, int] = dict.fromkeys(node_ids, 0)  # 0=unvisited, 1=visiting, 2=done
        stack: list[str] = []
        cycles: list[list[str]] = []
        seen_cycles: set[tuple[str, ...]] = set()

        def dfs(curr: str) -> None:
            color[curr] = 1
            stack.append(curr)
            for dep in self._records[curr].dependencies:
                nxt = dep.module_id
                if nxt not in node_ids:
                    continue
                if color[nxt] == 0:
                    dfs(nxt)
                elif color[nxt] == 1:
                    idx = stack.index(nxt)
                    cycle = [*stack[idx:], nxt]
                    key = tuple(cycle)
                    if key not in seen_cycles:
                        seen_cycles.add(key)
                        cycles.append(cycle)
            stack.pop()
            color[curr] = 2

        for mod_id in sorted(node_ids):
            if color[mod_id] == 0:
                dfs(mod_id)
        return cycles

    def validate_dependencies(self, *, enabled_only: bool = True) -> dict[str, object]:
        """Inspect dependency graph for missing, incompatible, or circular links."""
        scope = {
            mid
            for mid, rec in self._records.items()
            if (rec.enabled if enabled_only else True) and rec.status != "incompatible"
        }
        missing: list[dict[str, str]] = []
        incompatible: list[dict[str, str]] = []
        disabled_deps: list[dict[str, str]] = []

        for mid in sorted(scope):
            rec = self._records[mid]
            for dep in rec.dependencies:
                target = self._records.get(dep.module_id)
                if target is None:
                    missing.append(
                        {
                            "module": mid,
                            "dependency": dep.module_id,
                            "message": f"Module '{mid}' requires missing module '{dep.module_id}'.",
                            "recovery": (
                                f"Register '{dep.module_id}' or disable module '{mid}'."
                            ),
                        }
                    )
                    continue
                if target.status == "incompatible":
                    incompatible.append(
                        {
                            "module": mid,
                            "dependency": dep.module_id,
                            "message": (
                                f"Module '{mid}' depends on incompatible module '{dep.module_id}'."
                            ),
                            "recovery": f"Update '{dep.module_id}' or disable '{mid}'.",
                        }
                    )
                    continue
                if enabled_only and not target.enabled:
                    disabled_deps.append(
                        {
                            "module": mid,
                            "dependency": dep.module_id,
                            "message": (
                                f"Module '{mid}' depends on disabled module '{dep.module_id}'."
                            ),
                            "recovery": f"Enable '{dep.module_id}' or disable '{mid}'.",
                        }
                    )
                ok, reason = dep.is_satisfied_by(target.version)
                if not ok:
                    incompatible.append(
                        {
                            "module": mid,
                            "dependency": dep.module_id,
                            "message": (
                                f"Module '{mid}' dependency '{dep.module_id}' incompatible: "
                                f"{reason}"
                            ),
                            "recovery": (
                                f"Install a compatible version of '{dep.module_id}' "
                                f"or disable '{mid}'."
                            ),
                        }
                    )

        cycles = self._find_cycles(scope)
        ok = not missing and not incompatible and not disabled_deps and not cycles
        return {
            "ok": ok,
            "missing": missing,
            "incompatible": incompatible,
            "disabled": disabled_deps,
            "cycles": cycles,
        }

    def resolve_start_order(self) -> tuple[list[str], dict[str, tuple[str, str]]]:
        """Compute deterministic topological start order (deps before dependents).

        Returns `(ordered_ids, blocked_map)` where `blocked_map[mod_id]` holds
        `(reason, recovery_hint)` for enabled modules that cannot safely start.
        Unrelated healthy modules remain in `ordered_ids`.
        """
        enabled_ids = {
            mid
            for mid, rec in self._records.items()
            if rec.enabled and rec.status != "incompatible"
        }
        blocked: dict[str, tuple[str, str]] = {}

        # 1. Identify direct missing / disabled / incompatible dependencies.
        for mid in sorted(enabled_ids):
            rec = self._records[mid]
            for dep in rec.dependencies:
                target = self._records.get(dep.module_id)
                if target is None:
                    blocked[mid] = (
                        f"Missing dependency '{dep.module_id}'.",
                        f"Install/register '{dep.module_id}' or disable '{mid}'.",
                    )
                    break
                if target.status == "incompatible":
                    blocked[mid] = (
                        f"Dependency '{dep.module_id}' has incompatible API version.",
                        f"Update '{dep.module_id}' or disable '{mid}'.",
                    )
                    break
                if not target.enabled:
                    blocked[mid] = (
                        f"Dependency '{dep.module_id}' is disabled.",
                        f"Enable '{dep.module_id}' first or disable '{mid}'.",
                    )
                    break
                ok, reason = dep.is_satisfied_by(target.version)
                if not ok:
                    blocked[mid] = (
                        f"Dependency '{dep.module_id}' version mismatch: {reason}",
                        f"Use a compatible version of '{dep.module_id}' or disable '{mid}'.",
                    )
                    break

        # 2. Propagate blocked status downstream to dependents.
        changed = True
        while changed:
            changed = False
            for mid in sorted(enabled_ids - set(blocked)):
                for dep in self._records[mid].dependencies:
                    if dep.module_id in blocked:
                        blocked[mid] = (
                            f"Blocked because dependency '{dep.module_id}' cannot start.",
                            f"Fix dependency '{dep.module_id}' first.",
                        )
                        changed = True
                        break

        # 3. Kahn's algorithm on remaining runnable modules (also isolates cycles!).
        runnable = enabled_ids - set(blocked)
        in_degree: dict[str, int] = dict.fromkeys(runnable, 0)
        dependents_map: dict[str, list[str]] = {mid: [] for mid in runnable}

        for mid in runnable:
            for dep in self._records[mid].dependencies:
                if dep.module_id in runnable:
                    in_degree[mid] += 1
                    dependents_map[dep.module_id].append(mid)

        ready: list[str] = [mid for mid, deg in in_degree.items() if deg == 0]
        heapq.heapify(ready)
        ordered: list[str] = []

        while ready:
            curr = heapq.heappop(ready)
            ordered.append(curr)
            for nxt in sorted(dependents_map[curr]):
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    heapq.heappush(ready, nxt)

        # Any remaining runnable node is part of (or depends on) a cycle.
        stuck = runnable - set(ordered)
        if stuck:
            cycles = self._find_cycles(stuck)
            cycle_text = " -> ".join(cycles[0]) if cycles else "circular dependency"
            for mid in sorted(stuck):
                blocked[mid] = (
                    f"Circular dependency detected ({cycle_text}).",
                    "Break the circular dependency between the listed modules.",
                )

        return ordered, blocked

    def resolve_shutdown_order(self) -> list[str]:
        """Return reverse initialization order (dependents shut down before dependencies)."""
        if self._init_order:
            return list(reversed(self._init_order))
        ordered, _ = self.resolve_start_order()
        return list(reversed(ordered))

    def initialize_all(self) -> dict[str, object]:
        """Initialize enabled modules in dependency order with strict fault isolation."""
        ordered, blocked = self.resolve_start_order()
        initialized: list[str] = []
        failed: dict[str, str] = {}

        # Mark blocked modules safely without impacting healthy ones.
        for mid, (reason, hint) in blocked.items():
            rec = self._records[mid]
            rec.initialized = False
            rec.status = "blocked_dependency"
            rec.last_error = reason
            rec.recovery_hint = hint

        for mid in ordered:
            rec = self._records[mid]
            # Check if a dependency failed earlier in THIS initialization pass.
            failed_dep = next(
                (d.module_id for d in rec.dependencies if d.module_id in failed),
                None,
            )
            if failed_dep is not None:
                msg = f"Blocked because dependency '{failed_dep}' failed to initialize."
                rec.initialized = False
                rec.status = "blocked_dependency"
                rec.last_error = msg
                rec.recovery_hint = f"Fix module '{failed_dep}' and restart SAM."
                blocked[mid] = (msg, rec.recovery_hint)
                continue

            if rec.initialized:
                initialized.append(mid)
                continue

            try:
                init_fn = getattr(rec.instance, "initialize", None)
                if callable(init_fn):
                    init_fn()
                rec.initialized = True
                rec.init_failed = False
                rec.status = "initialized"
                rec.last_error = None
                rec.recovery_hint = None
                if mid not in self._init_order:
                    self._init_order.append(mid)
                initialized.append(mid)
            except Exception as exc:
                err_msg = str(exc)
                rec.initialized = False
                rec.init_failed = True
                rec.status = "error"
                rec.last_error = err_msg
                rec.recovery_hint = f"Inspect logs for '{mid}' or disable it via config."
                failed[mid] = err_msg

        return {
            "ok": not blocked and not failed,
            "order": initialized,
            "blocked": {k: {"error": v[0], "recovery": v[1]} for k, v in blocked.items()},
            "failed": failed,
        }

    def shutdown_all(self) -> dict[str, object]:
        """Shut down initialized modules in reverse dependency order with fault isolation."""
        shutdown_order = list(reversed(self._init_order))
        stopped: list[str] = []
        errors: dict[str, str] = {}

        for mid in shutdown_order:
            rec = self._records.get(mid)
            if rec is None or not rec.initialized:
                continue
            try:
                shutdown_fn = getattr(rec.instance, "shutdown", None)
                if callable(shutdown_fn):
                    shutdown_fn()
                stopped.append(mid)
            except Exception as exc:
                errors[mid] = str(exc)
                rec.last_error = f"Shutdown error: {exc}"
                rec.recovery_hint = f"Review cleanup logic for '{mid}'."
            finally:
                rec.initialized = False
                if rec.status == "initialized":
                    rec.status = "enabled" if rec.enabled else "disabled"

        self._init_order.clear()
        return {"ok": not errors, "order": stopped, "errors": errors}

    def set_enabled(
        self,
        module_id: str,
        enabled: bool,
        *,
        cascade: bool = False,
    ) -> ModuleRecord:
        """Safely enable or disable a module while respecting dependency rules."""
        record = self.get(module_id)
        if record.status == "incompatible" and enabled:
            raise ModuleRegistryError(
                f"Cannot enable incompatible module '{module_id}': {record.last_error}"
            )

        if not enabled:
            active_dependents = self.get_dependents(module_id, enabled_only=True)
            if active_dependents and not cascade:
                deps_text = ", ".join(active_dependents)
                raise ModuleRegistryError(
                    f"Cannot disable '{module_id}' while required by enabled module(s): "
                    f"{deps_text}. Disable dependents first or use cascade=True."
                )
            for dep_id in active_dependents:
                self.set_enabled(dep_id, False, cascade=True)

            if record.initialized:
                try:
                    shutdown_fn = getattr(record.instance, "shutdown", None)
                    if callable(shutdown_fn):
                        shutdown_fn()
                except Exception as exc:
                    record.last_error = f"Shutdown error: {exc}"
                finally:
                    record.initialized = False
                    if module_id in self._init_order:
                        self._init_order.remove(module_id)
            record.enabled = False
            record.status = "disabled"
            record.recovery_hint = None
            return record

        # Enabling: validate direct dependencies exist, are compatible, and enabled.
        for dep in record.dependencies:
            target = self._records.get(dep.module_id)
            if target is None:
                raise ModuleRegistryError(
                    f"Cannot enable '{module_id}': missing dependency '{dep.module_id}'."
                )
            if target.status == "incompatible":
                raise ModuleRegistryError(
                    f"Cannot enable '{module_id}': dependency '{dep.module_id}' is incompatible."
                )
            if not target.enabled:
                raise ModuleRegistryError(
                    f"Cannot enable '{module_id}': dependency '{dep.module_id}' is disabled. "
                    f"Enable '{dep.module_id}' first."
                )
            ok, reason = dep.is_satisfied_by(target.version)
            if not ok:
                raise ModuleRegistryError(
                    f"Cannot enable '{module_id}': dependency '{dep.module_id}' incompatible "
                    f"({reason})."
                )

        record.enabled = True
        record.status = "initialized" if record.initialized else "enabled"
        record.last_error = None
        record.recovery_hint = None
        return record

    def apply_config(self, module_config: dict[str, dict[str, bool]]) -> list[str]:
        """Apply enable/disable preferences safely, reporting unknown or blocked modules."""
        warnings: list[str] = []
        # Disable first (allowing dependents to be handled cleanly), then enable.
        to_disable = [
            mid for mid, cfg in module_config.items() if not bool(cfg.get("enabled", True))
        ]
        to_enable = [
            mid for mid, cfg in module_config.items() if bool(cfg.get("enabled", True))
        ]

        for module_id in sorted(to_disable):
            if module_id not in self._records:
                warnings.append(f"Configured module '{module_id}' is missing or not installed.")
                continue
            try:
                self.set_enabled(module_id, False, cascade=False)
            except ModuleRegistryError as exc:
                warnings.append(str(exc))

        for module_id in sorted(to_enable):
            if module_id not in self._records:
                warnings.append(f"Configured module '{module_id}' is missing or not installed.")
                continue
            try:
                self.set_enabled(module_id, True)
            except ModuleRegistryError as exc:
                warnings.append(str(exc))
        return warnings

    def list_modules(self) -> list[dict[str, object]]:
        return [self._records[k].to_summary() for k in sorted(self._records)]

    def diagnose_graph(self) -> dict[str, object]:
        """Return full dependency graph diagnostics with start/shutdown order & hints."""
        validation = self.validate_dependencies(enabled_only=True)
        start_order, blocked = self.resolve_start_order()
        return {
            "ok": bool(validation["ok"]) and not blocked,
            "start_order": start_order,
            "shutdown_order": self.resolve_shutdown_order(),
            "blocked": {k: {"error": v[0], "recovery": v[1]} for k, v in blocked.items()},
            "validation": validation,
            "modules": {
                mid: [d.to_dict() for d in self._records[mid].dependencies]
                for mid in sorted(self._records)
            },
        }

    def check_health(self) -> dict[str, dict[str, object]]:
        """Run isolated health checks on enabled modules without crashing SAM."""
        results: dict[str, dict[str, object]] = {}
        for module_id in sorted(self._records):
            record = self._records[module_id]
            if not record.enabled or record.instance is None:
                results[module_id] = {
                    "ok": record.status not in {"error", "blocked_dependency"},
                    "status": record.status,
                    "checked": False,
                    "error": record.last_error,
                    "recovery_hint": record.recovery_hint,
                }
                continue
            # A module that never started is not healthy, whatever its own check says.
            if record.status == "blocked_dependency" or record.init_failed:
                results[module_id] = {
                    "ok": False,
                    "status": record.status,
                    "checked": False,
                    "error": record.last_error,
                    "recovery_hint": record.recovery_hint,
                }
                continue
            try:
                payload = record.instance.health_check()
                ok = bool(payload.get("ok", True))
                if ok and record.status == "error":
                    # Module recovered on subsequent health check.
                    record.status = "initialized" if record.initialized else "enabled"
                    record.last_error = None
                    record.recovery_hint = None
                results[module_id] = {"ok": ok, "status": record.status, "details": payload}
            except Exception as exc:
                record.status = "error"
                record.last_error = str(exc)
                record.recovery_hint = f"Inspect logs for '{module_id}' or disable it via config."
                results[module_id] = {
                    "ok": False,
                    "status": "error",
                    "error": str(exc),
                    "recovery_hint": record.recovery_hint,
                }
        return results
