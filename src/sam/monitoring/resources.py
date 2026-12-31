"""On-demand, read-only CPU/RAM/disk/battery and optional lazy GPU monitor."""

from __future__ import annotations

import os
import shutil

# Fixed argv, shell=False, optional read-only nvidia-smi query only.
import subprocess  # nosec B404
from dataclasses import dataclass
from typing import Any

import psutil

from sam.core.errors import ResourceMonitorError


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    """Single point-in-time resource reading (no background polling)."""

    cpu_percent: float
    cpu_count_logical: int
    ram_total_mb: float
    ram_available_mb: float
    ram_used_percent: float
    process_rss_mb: float
    disk_total_gb: float
    disk_free_gb: float
    on_battery: bool | None
    battery_percent: float | None
    gpu: dict[str, Any] | None
    recommended_resource_mode: str
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpu_percent": round(self.cpu_percent, 1),
            "cpu_count_logical": self.cpu_count_logical,
            "ram_total_mb": round(self.ram_total_mb, 1),
            "ram_available_mb": round(self.ram_available_mb, 1),
            "ram_used_percent": round(self.ram_used_percent, 1),
            "process_rss_mb": round(self.process_rss_mb, 2),
            "disk_total_gb": round(self.disk_total_gb, 2),
            "disk_free_gb": round(self.disk_free_gb, 2),
            "on_battery": self.on_battery,
            "battery_percent": round(self.battery_percent, 1)
            if self.battery_percent is not None
            else None,
            "gpu": self.gpu,
            "recommended_resource_mode": self.recommended_resource_mode,
            "warnings": list(self.warnings),
        }


def _query_nvidia_gpu_lazy() -> dict[str, Any]:
    """Read basic VRAM stats via `nvidia-smi` on explicit demand only."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "reason": "nvidia-smi not found on PATH"}

    try:
        # Fixed args, no shell, read-only GPU query with short timeout.
        proc = subprocess.run(  # noqa: S603  # nosec B603
            [
                exe,
                "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "reason": f"nvidia-smi failed: {exc}"}

    if proc.returncode != 0 or not proc.stdout.strip():
        return {"available": False, "reason": proc.stderr.strip() or "no GPU output"}

    first_line = proc.stdout.strip().splitlines()[0]
    parts = [p.strip() for p in first_line.split(",")]
    if len(parts) < 4:
        return {"available": False, "reason": "unexpected nvidia-smi output format"}

    try:
        return {
            "available": True,
            "name": parts[0],
            "memory_total_mb": int(float(parts[1])),
            "memory_free_mb": int(float(parts[2])),
            "driver_version": parts[3],
        }
    except ValueError:
        return {"available": False, "reason": "failed parsing nvidia-smi numeric values"}


class ResourceMonitor:
    """Lazy, zero-background-thread system resource monitor."""

    def __init__(
        self,
        *,
        low_ram_free_mb: int = 2048,
        eco_on_battery: bool = True,
    ) -> None:
        self.low_ram_free_mb = low_ram_free_mb
        self.eco_on_battery = eco_on_battery

    def gpu(self) -> dict[str, Any]:
        """Ask the graphics card once."""
        return _query_nvidia_gpu_lazy()

    def snapshot(
        self,
        *,
        include_gpu: bool = False,
        disk_path: str | None = None,
    ) -> ResourceSnapshot:
        """Capture one read-only snapshot without modifying any system settings."""
        warnings: list[str] = []
        try:
            # interval=None avoids blocking or spawning background CPU samplers.
            cpu_percent = float(psutil.cpu_percent(interval=None))
            cpu_count = int(psutil.cpu_count(logical=True) or 1)
            mem = psutil.virtual_memory()
            ram_total_mb = mem.total / (1024 * 1024)
            ram_avail_mb = mem.available / (1024 * 1024)
            ram_used_pct = float(mem.percent)
            proc = psutil.Process(os.getpid())
            rss_mb = proc.memory_info().rss / (1024 * 1024)
            target_disk = disk_path or os.getcwd()
            disk = psutil.disk_usage(target_disk)
            disk_total_gb = disk.total / (1024**3)
            disk_free_gb = disk.free / (1024**3)
        except Exception as exc:
            raise ResourceMonitorError(f"Failed to read system resources: {exc}") from exc

        on_battery: bool | None = None
        battery_pct: float | None = None
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                on_battery = not bool(batt.power_plugged)
                battery_pct = float(batt.percent)
        except Exception as exc:
            warnings.append(f"Battery status unavailable: {exc}")

        gpu_info: dict[str, Any] | None = None
        if include_gpu:
            gpu_info = self.gpu()

        recommended = "normal"
        if ram_avail_mb < self.low_ram_free_mb:
            recommended = "low_resource"
            warnings.append(
                f"Low free RAM ({ram_avail_mb:.0f} MB < {self.low_ram_free_mb} MB threshold)."
            )
        elif self.eco_on_battery and on_battery:
            recommended = "eco"

        return ResourceSnapshot(
            cpu_percent=cpu_percent,
            cpu_count_logical=cpu_count,
            ram_total_mb=ram_total_mb,
            ram_available_mb=ram_avail_mb,
            ram_used_percent=ram_used_pct,
            process_rss_mb=rss_mb,
            disk_total_gb=disk_total_gb,
            disk_free_gb=disk_free_gb,
            on_battery=on_battery,
            battery_percent=battery_pct,
            gpu=gpu_info,
            recommended_resource_mode=recommended,
            warnings=tuple(warnings),
        )
