"""Tests for SAM ModuleRegistry validation, enable/disable, and trust rules."""

from __future__ import annotations

import pytest

from sam.core.errors import ModuleRegistryError
from sam.core.modules import SAM_MODULE_API_VERSION, BuiltinModule, ModuleRegistry


def test_register_enable_disable_and_health() -> None:
    reg = ModuleRegistry()
    mod = BuiltinModule(
        module_id="sample_mod",
        name="Sample",
        version="0.1.0",
        description="Test module",
    )
    reg.register(mod, trusted_builtin=True, enabled=True)
    assert reg.get("sample_mod").status == "enabled"
    assert reg.check_health()["sample_mod"]["ok"] is True

    reg.set_enabled("sample_mod", False)
    assert reg.get("sample_mod").status == "disabled"
    assert reg.check_health()["sample_mod"]["checked"] is False


def test_rejects_untrusted_module_auto_execution() -> None:
    reg = ModuleRegistry()
    mod = BuiltinModule(
        module_id="third_party",
        name="Untrusted",
        version="0.1.0",
        description="Should not run",
    )
    with pytest.raises(ModuleRegistryError, match="disabled"):
        reg.register(mod, trusted_builtin=False)


def test_rejects_invalid_and_duplicate_modules() -> None:
    reg = ModuleRegistry()
    with pytest.raises(ModuleRegistryError):
        reg.register(object(), trusted_builtin=True)

    bad_id = BuiltinModule(
        module_id="INVALID-ID!",
        name="Bad",
        version="0.1.0",
        description="Bad ID",
    )
    with pytest.raises(ModuleRegistryError):
        reg.register(bad_id, trusted_builtin=True)

    valid = BuiltinModule(
        module_id="valid_mod",
        name="Valid",
        version="0.1.0",
        description="Valid",
    )
    reg.register(valid, trusted_builtin=True)
    with pytest.raises(ModuleRegistryError, match="already registered"):
        reg.register(valid, trusted_builtin=True)


def test_incompatible_api_version_cannot_be_enabled() -> None:
    reg = ModuleRegistry(supported_api_version=SAM_MODULE_API_VERSION)
    incompat = BuiltinModule(
        module_id="future_mod",
        name="Future",
        version="9.0.0",
        api_version=99,
        description="Incompatible API",
    )
    rec = reg.register(incompat, trusted_builtin=True, enabled=True)
    assert rec.status == "incompatible"
    assert rec.enabled is False
    with pytest.raises(ModuleRegistryError, match="incompatible"):
        reg.set_enabled("future_mod", True)


def test_missing_configured_module_reports_warning() -> None:
    reg = ModuleRegistry()
    warnings = reg.apply_config({"ghost_mod": {"enabled": True}})
    assert any("ghost_mod" in w for w in warnings)


def test_module_health_exception_is_isolated() -> None:
    def boom() -> dict[str, object]:
        raise RuntimeError("boom!")

    reg = ModuleRegistry()
    reg.register(
        BuiltinModule(
            module_id="flaky_mod",
            name="Flaky",
            version="0.1.0",
            description="Throws in health_check",
            health_fn=boom,
        )
    )
    health = reg.check_health()
    assert health["flaky_mod"]["ok"] is False
    assert reg.get("flaky_mod").status == "error"


def test_a_module_that_failed_to_start_is_not_reported_healthy() -> None:
    def fail() -> None:
        raise RuntimeError("no start")

    registry = ModuleRegistry()
    registry.register(
        BuiltinModule(
            module_id="demo", name="Demo", version="1", description="", init_fn=fail
        )
    )
    registry.initialize_all()
    for _ in range(2):  # The first check used to clear the error for the second one.
        health = registry.check_health()["demo"]
        assert health["ok"] is False
        assert health["error"] == "no start"
