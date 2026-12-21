"""Integration tests for SamApp lifecycle, safe-mode recovery, and error isolation."""

from __future__ import annotations

from pathlib import Path

import pytest

from sam.core.app import SamApp
from sam.personality.loader import PersonalityLoader


def test_normal_and_repeated_start_shutdown(temp_workspace: Path) -> None:
    app = SamApp(root=temp_workspace)
    for _ in range(3):
        status = app.start()
        assert status["ok"] is True
        assert status["status"] == "healthy"
        assert status["personality_loaded"] is True
        # Calling start() again while running is idempotent
        again = app.start()
        assert again["ok"] is True
        stop = app.shutdown()
        assert stop["status"] == "stopped"
        # Repeated shutdown is safe
        assert app.shutdown()["status"] == "already_stopped"


def test_tampered_constitution_enters_safe_mode(
    temp_workspace: Path, copied_constitution: Path
) -> None:
    copied_constitution.write_text(
        copied_constitution.read_text(encoding="utf-8") + " ", encoding="utf-8"
    )
    app = SamApp(
        root=temp_workspace,
        personality_loader=PersonalityLoader(manifest_path=copied_constitution),
    )
    try:
        status = app.start()
        assert status["ok"] is False
        assert status["safe_mode"] is True
        assert status["status"] == "safe_mode"
        assert status["personality_loaded"] is False
    finally:
        app.shutdown()


def test_corrupt_config_recovers_and_starts_healthy(temp_workspace: Path) -> None:
    (temp_workspace / "config" / "local_config.json").write_text("{corrupt", encoding="utf-8")
    app = SamApp(root=temp_workspace)
    try:
        status = app.start()
        assert status["ok"] is True
        assert any("recovered safe defaults" in w for w in status["warnings"])
    finally:
        app.shutdown()


def test_toggle_module_persists_to_config(temp_workspace: Path) -> None:
    app = SamApp(root=temp_workspace)
    try:
        app.start()
        res = app.set_module_enabled("resources", False)
        assert res["ok"] is True
        assert app.registry.get("resources").enabled is False
    finally:
        app.shutdown()

    # Restarting SAM respects the persisted disabled flag
    app2 = SamApp(root=temp_workspace)
    try:
        app2.start()
        assert app2.registry.get("resources").enabled is False
    finally:
        app2.shutdown()


def test_diagnose_handles_resource_monitor_failure(
    temp_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sam.core.errors import ResourceMonitorError
    from sam.monitoring.resources import ResourceMonitor

    def fail_snap(self, **kwargs):
        raise ResourceMonitorError("telemetry offline")

    monkeypatch.setattr(ResourceMonitor, "snapshot", fail_snap)
    app = SamApp(root=temp_workspace)
    diag = app.diagnose(include_gpu=False)
    assert "error" in diag["resources"]
    assert diag["personality"]["integrity_verified"] is True
    assert diag["diagnose_ms"] >= 0.0


def test_module_discovery_returns_trusted_builtins(temp_workspace: Path) -> None:
    app = SamApp(root=temp_workspace)
    discovered = app.discover_builtin_modules()
    ids = {m.module_id for m in discovered}
    assert ids == {"personality", "resources", "diagnostics"}
