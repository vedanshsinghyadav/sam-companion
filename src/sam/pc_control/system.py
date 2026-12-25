"""Look at the computer: hardware, disks, network, startup apps, and health.

Everything is read once, when asked. Nothing watches in the background.
"""

from __future__ import annotations

import os
import platform
import socket
import time
import winreg
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psutil

from sam.monitoring.resources import ResourceMonitor
from sam.pc_control import windows
from sam.pc_control.errors import BlockedError, PCControlError
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk

_GB = 1024**3
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_RUN = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
_PAGES = {
    "storage": "ms-settings:storagesense",
    "startup apps": "ms-settings:startupapps",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "power": "ms-settings:powersleep",
    "network": "ms-settings:network-status",
    "windows update": "ms-settings:windowsupdate",
    "bluetooth": "ms-settings:bluetooth",
    "apps": "ms-settings:appsfeatures",
}
# Turning one of these off would weaken the protection of the computer.
_SECURITY_WORDS = (
    "security", "defender", "antivirus", "firewall", "mcafee", "norton", "kaspersky", "avast",
    "avg", "bitdefender", "eset", "malwarebytes", "sophos", "trend micro", "quick heal",
    "quickheal", "f-secure", "webroot", "k7", "guardian", "crowdstrike", "sentinel",
)  # fmt: skip


def is_security_software(text: str) -> bool:
    return any(word in text.lower() for word in _SECURITY_WORDS)


def overview(*, gpu: bool = False) -> dict[str, Any]:
    psutil.cpu_percent()  # The first reading has nothing to compare with.
    time.sleep(0.2)
    snap = ResourceMonitor().snapshot(include_gpu=gpu, disk_path=os.environ["SYSTEMDRIVE"] + "\\")
    freq = psutil.cpu_freq()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append(
            {"drive": part.mountpoint, "total_gb": round(usage.total / _GB, 1),
             "free_gb": round(usage.free / _GB, 1), "used_percent": usage.percent}
        )  # fmt: skip
    return {
        "windows": f"{platform.system()} {platform.release()} ({platform.version()})",
        "processor": platform.processor(),
        "cpu_percent": snap.cpu_percent,
        "cpu_cores": psutil.cpu_count(logical=False),
        "cpu_threads": snap.cpu_count_logical,
        "cpu_mhz": round(freq.current) if freq else None,
        "ram_total_gb": round(snap.ram_total_mb / 1024, 1),
        "ram_free_gb": round(snap.ram_available_mb / 1024, 1),
        "ram_used_percent": snap.ram_used_percent,
        "disks": disks,
        "battery_percent": snap.battery_percent,
        "on_battery": snap.on_battery,
        "hours_since_start": round((time.time() - psutil.boot_time()) / 3600, 1),
        "gpu": snap.gpu,
    }


def heaviest(limit: int = 8) -> list[dict[str, Any]]:
    """Programs with the most memory. Processes of one program are added up."""
    total: dict[str, list[float]] = {}
    for process in psutil.process_iter(["name", "memory_info"]):
        memory = process.info["memory_info"]
        if memory is not None and process.info["name"]:
            found = total.setdefault(process.info["name"], [0, 0])
            found[0] += memory.rss / 1024**2
            found[1] += 1
    ranked = sorted(total.items(), key=lambda item: -item[1][0])[:limit]
    return [{"program": n, "memory_mb": round(mb), "processes": int(c)} for n, (mb, c) in ranked]


def _values(root: int, path: str) -> dict[str, Any]:
    found = {}
    try:
        with winreg.OpenKey(root, path) as key:
            for index in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, index)
                found[name] = value
    except OSError:
        pass
    return found


def startup_apps() -> list[dict[str, Any]]:
    """Programs that start with Windows. Their command lines are not shown."""
    found = []
    places = ((winreg.HKEY_CURRENT_USER, "you"), (winreg.HKEY_LOCAL_MACHINE, "all users"))
    for root, owner in places:
        switches = _values(root, APPROVED_RUN)
        for name in _values(root, _RUN):
            found.append({"name": name, "for": owner, "on": _is_on(switches.get(name))})
    for variable, owner in (("APPDATA", "you"), ("ProgramData", "all users")):
        folder = Path(os.environ[variable], r"Microsoft\Windows\Start Menu\Programs\Startup")
        if folder.is_dir():
            found += [
                {"name": f.stem, "for": owner, "on": True, "place": "Startup folder"}
                for f in folder.iterdir()
                if f.suffix.lower() == ".lnk"
            ]
    return found


def _is_on(switch: Any) -> bool:
    """Windows keeps the switch of Task Manager here. An odd first byte means off."""
    return not (isinstance(switch, bytes) and switch and switch[0] & 1)


def network() -> dict[str, Any]:
    """Describe the adapters that are connected. Sends nothing."""
    stats = psutil.net_if_stats()
    adapters = []
    for name, addresses in psutil.net_if_addrs().items():
        if not stats.get(name) or not stats[name].isup or name.lower().startswith("loopback"):
            continue
        own = [a.address for a in addresses if a.family == socket.AF_INET]
        adapters.append({"name": name, "ipv4": own, "speed_mbit": stats[name].speed})
    used = psutil.net_io_counters()
    return {
        "computer": socket.gethostname(),
        "adapters": adapters,
        "received_gb": round(used.bytes_recv / _GB, 2),
        "sent_gb": round(used.bytes_sent / _GB, 2),
    }


def health() -> dict[str, Any]:
    """Look for the usual reasons why a computer is slow, and say what helps."""
    look, advice = overview(), []
    if look["ram_used_percent"] >= 85:
        top = ", ".join(p["program"] for p in heaviest(3))
        advice.append(f"Memory is nearly full. The biggest programs are {top}.")
    if look["cpu_percent"] >= 85:
        advice.append("The processor is very busy right now.")
    for disk in look["disks"]:
        if disk["free_gb"] < 15 or disk["used_percent"] >= 92:
            advice.append(
                f"Drive {disk['drive']} has only {disk['free_gb']} GB left. Free some space, "
                "for example in Settings > Storage."
            )
    if look["hours_since_start"] > 24 * 7:
        advice.append("Windows has run for over a week. A restart often helps.")
    starting = [a for a in startup_apps() if a["on"]]
    if len(starting) > 8:
        advice.append(f"{len(starting)} apps start with Windows. Turn off those you don't need.")
    protection = windows.security_state()
    for name, state in protection.items():
        if state == "needs attention":
            advice.append(f"Windows says that the {name} needs attention. Open Windows Security.")
    if look["on_battery"] and (look["battery_percent"] or 100) < 20:
        advice.append("The battery is low, so Windows may slow things down.")
    return {
        "cpu_percent": look["cpu_percent"],
        "ram_used_percent": look["ram_used_percent"],
        "disks": look["disks"],
        "hours_since_start": look["hours_since_start"],
        "startup_apps_on": len(starting),
        "protection": protection,
        "biggest_programs": heaviest(5),
        "advice": advice or ["Everything looks fine."],
    }


class _Look(Action):
    """A reading without parameters."""

    permission = "system"
    title = ""

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, self.title, "this computer")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        data = self.read()
        return Done(self.tell(data), data)

    def read(self) -> Any:
        raise NotImplementedError

    def tell(self, data: Any) -> str:
        raise NotImplementedError


class Overview(_Look):
    id = "system.overview"
    about = "processor, memory, graphics card, disks, battery"
    title = "Look at the hardware"

    def read(self) -> Any:
        return overview(gpu=True)

    def tell(self, data: Any) -> str:
        text = (
            f"CPU {data['cpu_percent']:.0f}%, memory {data['ram_used_percent']:.0f}% used "
            f"({data['ram_free_gb']} of {data['ram_total_gb']} GB free)"
        )
        for disk in data["disks"]:
            text += f", drive {disk['drive'][:2]} {disk['free_gb']:.0f} GB free"
        if data["battery_percent"] is not None:
            text += f", battery {data['battery_percent']:.0f}%"
        return text + "."


class Processes(_Look):
    id = "system.processes"
    about = "the programs that use the most memory"
    title = "Look at the running programs"

    def read(self) -> Any:
        return heaviest(12)

    def tell(self, data: Any) -> str:
        top = ", ".join(f"{p['program']} {p['memory_mb']} MB" for p in data[:5])
        return f"Most memory: {top}."


class Startup(_Look):
    id = "system.startup"
    about = "the apps that start with Windows"
    title = "Look at the startup apps"

    def read(self) -> Any:
        return startup_apps()

    def tell(self, data: Any) -> str:
        on = [a["name"] for a in data if a["on"]]
        return f"{len(on)} apps start with Windows: {', '.join(on) or 'none'}."


class Network(_Look):
    id = "system.network"
    about = "network adapters and addresses"
    title = "Look at the network settings"

    def read(self) -> Any:
        return network()

    def tell(self, data: Any) -> str:
        names = ", ".join(a["name"] for a in data["adapters"])
        return f"Connected adapters: {names or 'none'}."


class Health(_Look):
    id = "system.health"
    about = "find common reasons for a slow computer, with advice"
    title = "Check the health of the computer"

    def read(self) -> Any:
        return health()

    def tell(self, data: Any) -> str:
        return " ".join(data["advice"])


class SettingsPage(Action):
    id = "settings.open"
    permission = "settings"
    about = "open a page of Windows Settings, where you change things yourself"
    params = {"page": f"one of: {', '.join(_PAGES)}"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        page = params["page"].strip().lower()
        if page not in _PAGES:
            raise PCControlError(f"I know these pages: {', '.join(_PAGES)}.")
        return self.plan(
            params, f"Open the Settings page '{page}'", page, Risk.LOW,
            undo="close the window; opening it changes nothing",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        windows.open_with_shell(_PAGES[plan.target])
        return Done(f"I opened Settings at '{plan.target}'.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            for _, pid in windows.app_windows():
                if windows.exe_of(pid).lower().endswith("systemsettings.exe"):
                    return Check(True, "the Settings window is open")
            time.sleep(0.2)
        return Check(None, "I did not see the Settings window")


class StartupSwitch(Action):
    """The same switch as in Task Manager. The program itself stays installed."""

    id = "settings.startup_app"
    permission = "settings"
    about = "let an app start with Windows, or stop that"
    params = {"name": "the name from system.startup", "on": "yes or no"}

    root = winreg.HKEY_CURRENT_USER
    run_path = _RUN
    switch_path = APPROVED_RUN

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        wanted = params["on"].strip().lower()
        if wanted not in ("yes", "no"):
            raise PCControlError("'on' must be yes or no.")
        entries = _values(self.root, self.run_path)
        name = next((n for n in entries if n.casefold() == params["name"].strip().casefold()), "")
        if not name:
            raise PCControlError(
                "I can only switch startup apps that belong to your own account. "
                "See the names with: sam pc do system.startup"
            )
        if wanted == "no" and (
            is_security_software(name) or is_security_software(str(entries[name]))
        ):
            raise BlockedError(f"{name} protects your computer, so I never turn it off.")
        is_on = _is_on(_values(self.root, self.switch_path).get(name))
        if is_on == (wanted == "yes"):
            raise PCControlError(f"{name} is already {'on' if is_on else 'off'}.")
        word, back = ("on", "no") if wanted == "yes" else ("off", "yes")
        return self.plan(
            params, f"Turn the startup app '{name}' {word}", name, Risk.SENSITIVE,
            changes=(f"{name}: start with Windows {'off -> on' if word == 'on' else 'on -> off'}",),
            state=[name, is_on, str(entries[name])],
            undo=f"sam pc do settings.startup_app name=\"{name}\" on={back}",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        on = plan.params["on"].strip().lower() == "yes"
        value = bytes([2 if on else 3]) + bytes(11)
        with winreg.CreateKey(self.root, self.switch_path) as key:
            winreg.SetValueEx(key, plan.target, 0, winreg.REG_BINARY, value)
        return Done(f"{plan.target} will {'now' if on else 'no longer'} start with Windows.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        on = plan.params["on"].strip().lower() == "yes"
        now = _is_on(_values(self.root, self.switch_path).get(plan.target))
        return Check(now == on, "the switch was read back")


ACTIONS = (Overview, Processes, Startup, Network, Health, SettingsPage, StartupSwitch)
