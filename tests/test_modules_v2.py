"""Comprehensive V2 tests for dependency graph, fault isolation, and V1 compatibility."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from sam.core.config import DEFAULT_CONFIG, validate_config
from sam.core.errors import ModuleRegistryError
from sam.core.modules import (
    BuiltinModule,
    DependencySpec,
    ModuleRegistry,
    parse_semver,
)


def _mod(
    module_id: str,
    *,
    version: str = "1.0.0",
    api_version: int = 1,
    deps: tuple[DependencySpec | str, ...] = (),
    events: list[str] | None = None,
    init_fail: bool = False,
    shutdown_fail: bool = False,
    module_path: Path | str | None = None,
) -> BuiltinModule:
    def _init() -> None:
        if init_fail:
            raise RuntimeError(f"{module_id} init failed")
        if events is not None:
            events.append(f"init:{module_id}")

    def _shutdown() -> None:
        if shutdown_fail:
            raise RuntimeError(f"{module_id} shutdown failed")
        if events is not None:
            events.append(f"stop:{module_id}")

    return BuiltinModule(
        module_id=module_id,
        name=f"Mod {module_id}",
        version=version,
        api_version=api_version,
        description=f"Test module {module_id}",
        dependencies=deps,
        module_path=module_path,
        init_fn=_init,
        shutdown_fn=_shutdown,
    )


def test_parse_semver() -> None:
    assert parse_semver("0.2.0") == (0, 2, 0)
    assert parse_semver("10.1.3") == (10, 1, 3)
    assert parse_semver("invalid") is None
    assert parse_semver("1.2") is None


def test_valid_dependency_chain_init_and_reverse_shutdown_order() -> None:
    events: list[str] = []
    reg = ModuleRegistry()
    # Register in reverse order intentionally to verify topological sorting.
    reg.register(_mod("app_ui", deps=("memory",), events=events))
    reg.register(_mod("memory", deps=("storage",), events=events))
    reg.register(_mod("storage", events=events))

    init_res = reg.initialize_all()
    assert init_res["ok"] is True
    assert init_res["order"] == ["storage", "memory", "app_ui"]
    assert events == ["init:storage", "init:memory", "init:app_ui"]

    # Repeated initialize_all is idempotent and does not re-run init hooks.
    init_again = reg.initialize_all()
    assert init_again["ok"] is True
    assert events == ["init:storage", "init:memory", "init:app_ui"]

    stop_res = reg.shutdown_all()
    assert stop_res["ok"] is True
    assert stop_res["order"] == ["app_ui", "memory", "storage"]
    assert events[3:] == ["stop:app_ui", "stop:memory", "stop:storage"]

    # Repeated shutdown_all is safe.
    assert reg.shutdown_all()["order"] == []


def test_multiple_independent_modules_ordered_deterministically() -> None:
    reg = ModuleRegistry()
    for mid in ("zeta", "alpha", "mid"):
        reg.register(_mod(mid))
    order, blocked = reg.resolve_start_order()
    assert order == ["alpha", "mid", "zeta"]
    assert blocked == {}


def test_missing_dependency_blocks_dependent_only() -> None:
    events: list[str] = []
    reg = ModuleRegistry()
    reg.register(_mod("needs_ghost", deps=("ghost",), events=events))
    reg.register(_mod("healthy", events=events))

    validation = reg.validate_dependencies()
    assert validation["ok"] is False
    assert validation["missing"][0]["dependency"] == "ghost"

    res = reg.initialize_all()
    assert res["ok"] is False
    assert res["order"] == ["healthy"]
    assert "needs_ghost" in res["blocked"]
    assert "recovery" in res["blocked"]["needs_ghost"]
    assert reg.get("needs_ghost").status == "blocked_dependency"
    assert reg.get("healthy").status == "initialized"


def test_circular_dependency_detected_and_isolated() -> None:
    events: list[str] = []
    reg = ModuleRegistry()
    reg.register(_mod("mod_a", deps=("mod_b",), events=events))
    reg.register(_mod("mod_b", deps=("mod_c",), events=events))
    reg.register(_mod("mod_c", deps=("mod_a",), events=events))
    reg.register(_mod("alone", events=events))

    val = reg.validate_dependencies()
    assert val["ok"] is False
    assert len(val["cycles"]) >= 1

    res = reg.initialize_all()
    assert res["ok"] is False
    assert res["order"] == ["alone"]
    assert set(res["blocked"].keys()) == {"mod_a", "mod_b", "mod_c"}
    assert "init:alone" in events


def test_incompatible_version_dependency_rejected() -> None:
    reg = ModuleRegistry()
    reg.register(_mod("core_lib", version="0.5.0"))
    reg.register(
        _mod(
            "feature_a",
            deps=(DependencySpec("core_lib", min_version="1.0.0", max_version="2.0.0"),),
        )
    )
    val = reg.validate_dependencies()
    assert val["ok"] is False
    assert len(val["incompatible"]) == 1

    res = reg.initialize_all()
    assert res["order"] == ["core_lib"]
    assert "feature_a" in res["blocked"]


def test_incompatible_api_dependency_blocks_dependent() -> None:
    reg = ModuleRegistry(supported_api_version=1)
    reg.register(_mod("old_dep", api_version=9))
    reg.register(_mod("consumer", deps=("old_dep",)))
    assert reg.get("old_dep").status == "incompatible"
    res = reg.initialize_all()
    assert "consumer" in res["blocked"]


def test_invalid_dependency_metadata_rejected() -> None:
    with pytest.raises(ModuleRegistryError):
        DependencySpec("../evil")
    with pytest.raises(ModuleRegistryError):
        DependencySpec("ok_id", min_version="bad")
    with pytest.raises(ModuleRegistryError):
        DependencySpec("ok_id", min_version="2.0.0", max_version="1.0.0")

    reg = ModuleRegistry()
    with pytest.raises(ModuleRegistryError, match="self"):
        reg.register(_mod("self_dep", deps=("self_dep",)))
    with pytest.raises(ModuleRegistryError, match="duplicate"):
        reg.register(_mod("dup_dep", deps=("base", "base")))
    with pytest.raises(ModuleRegistryError, match="list or tuple"):
        reg.register(_mod("bad_type", deps="not_a_tuple"))  # type: ignore[arg-type]


def test_fault_isolation_init_and_shutdown_failures() -> None:
    events: list[str] = []
    reg = ModuleRegistry()
    reg.register(_mod("bad_base", init_fail=True, events=events))
    reg.register(_mod("bad_child", deps=("bad_base",), events=events))
    reg.register(_mod("good_a", shutdown_fail=True, events=events))
    reg.register(_mod("good_b", deps=("good_a",), events=events))

    init_res = reg.initialize_all()
    assert init_res["ok"] is False
    assert "bad_base" in init_res["failed"]
    assert "bad_child" in init_res["blocked"]
    assert init_res["order"] == ["good_a", "good_b"]
    assert reg.get("bad_base").status == "error"
    assert reg.get("bad_base").recovery_hint is not None

    stop_res = reg.shutdown_all()
    assert stop_res["ok"] is False
    assert "good_a" in stop_res["errors"]
    # good_b still shut down cleanly even though good_a errored!
    assert "stop:good_b" in events
    assert reg.get("good_a").initialized is False
    assert reg.get("good_b").initialized is False


def test_module_health_failure_and_recovery() -> None:
    state = {"fail": True}

    def flaky_health() -> dict[str, object]:
        if state["fail"]:
            raise RuntimeError("temporary glitch")
        return {"ok": True, "recovered": True}

    reg = ModuleRegistry()
    reg.register(
        BuiltinModule(
            module_id="flaky",
            name="Flaky",
            version="0.2.0",
            description="Recovers on second check",
            health_fn=flaky_health,
        )
    )
    reg.initialize_all()
    first = reg.check_health()
    assert first["flaky"]["ok"] is False
    assert reg.get("flaky").status == "error"

    state["fail"] = False
    second = reg.check_health()
    assert second["flaky"]["ok"] is True
    assert reg.get("flaky").status == "initialized"


def test_enable_disable_dependency_rules_and_cascade() -> None:
    reg = ModuleRegistry()
    reg.register(_mod("base"))
    reg.register(_mod("child", deps=("base",)))
    reg.initialize_all()

    with pytest.raises(ModuleRegistryError, match="required by"):
        reg.set_enabled("base", False, cascade=False)

    reg.set_enabled("base", False, cascade=True)
    assert reg.get("base").enabled is False
    assert reg.get("child").enabled is False

    with pytest.raises(ModuleRegistryError, match="disabled"):
        reg.set_enabled("child", True)

    reg.set_enabled("base", True)
    reg.set_enabled("child", True)
    assert reg.get("child").enabled is True


def test_windows_module_path_traversal_blocked(tmp_path: Path) -> None:
    reg = ModuleRegistry(allowed_base_dir=tmp_path / "safe_root")
    (tmp_path / "safe_root").mkdir()
    with pytest.raises(ModuleRegistryError, match="unsafe module_path"):
        reg.register(_mod("escape_mod", module_path="../outside.py"))
    rec = reg.register(_mod("inside_mod", module_path="src/inside.py"))
    assert rec.module_id == "inside_mod"


def test_untrusted_module_rejected_v2() -> None:
    reg = ModuleRegistry()
    with pytest.raises(ModuleRegistryError, match="disabled"):
        reg.register(_mod("external"), trusted_builtin=False)


def test_backward_compatibility_with_v1_module_and_config() -> None:
    reg = ModuleRegistry()
    # V1-style BuiltinModule (no dependencies, no init_fn, no shutdown_fn)
    v1_mod = BuiltinModule(
        module_id="legacy_v1",
        name="Legacy V1",
        version="0.1.0",
        description="V1-compatible module",
    )
    reg.register(v1_mod)
    assert reg.initialize_all()["ok"] is True
    assert reg.check_health()["legacy_v1"]["ok"] is True
    assert reg.shutdown_all()["ok"] is True

    # V1-style config (app.version == "0.1.0") remains valid in V2.
    v1_cfg = copy.deepcopy(DEFAULT_CONFIG)
    v1_cfg["app"]["version"] = "0.1.0"
    v1_cfg["app"]["roadmap_version"] = "V1"
    assert validate_config(v1_cfg) == []
