"""Tests for lazy read-only ResourceMonitor and GPU handling."""

from __future__ import annotations

import types

import pytest

from sam.core.errors import ResourceMonitorError
from sam.monitoring import resources as res_mod
from sam.monitoring.resources import ResourceMonitor


def test_snapshot_without_gpu_does_not_call_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"gpu": False}

    def fail_if_called():
        called["gpu"] = True
        raise AssertionError("nvidia-smi must not be called when include_gpu=False")

    monkeypatch.setattr(res_mod, "_query_nvidia_gpu_lazy", fail_if_called)
    snap = ResourceMonitor().snapshot(include_gpu=False)
    assert called["gpu"] is False
    assert snap.gpu is None
    assert snap.ram_total_mb > 0
    assert snap.process_rss_mb > 0


def test_snapshot_low_ram_recommends_low_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_mem = types.SimpleNamespace(total=16 * 1024**3, available=512 * 1024**2, percent=96.0)
    monkeypatch.setattr(res_mod.psutil, "virtual_memory", lambda: fake_mem)
    snap = ResourceMonitor(low_ram_free_mb=2048).snapshot(include_gpu=False)
    assert snap.recommended_resource_mode == "low_resource"
    assert snap.warnings


def test_snapshot_handles_psutil_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom():
        raise OSError("kernel error")

    monkeypatch.setattr(res_mod.psutil, "virtual_memory", boom)
    with pytest.raises(ResourceMonitorError, match="Failed to read system resources"):
        ResourceMonitor().snapshot()


def test_snapshot_handles_missing_battery_and_missing_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    def batt_boom():
        raise RuntimeError("no battery sensor")

    monkeypatch.setattr(res_mod.psutil, "sensors_battery", batt_boom)
    monkeypatch.setattr(res_mod.shutil, "which", lambda _name: None)
    snap = ResourceMonitor().snapshot(include_gpu=True)
    assert snap.on_battery is None
    assert snap.gpu is not None and snap.gpu["available"] is False
    assert any("Battery status unavailable" in w for w in snap.warnings)
