"""Looking at the computer, startup apps, and apps with windows."""

from __future__ import annotations

import subprocess
import sys
import uuid
import winreg
from collections.abc import Iterator
from pathlib import Path

import psutil
import pytest

from pc_fakes import Desk
from sam.pc_control import apps, system, windows
from sam.pc_control.errors import BlockedError, NotAllowedError, PCControlError
from sam.pc_control.model import Risk, Status


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def test_every_look_is_read_only_and_works(desk: Desk) -> None:
    for name in ("overview", "processes", "startup", "network", "health"):
        proposal = desk.plan(f"system.{name}")
        assert proposal.plan.risk is Risk.READ
        assert not proposal.needs_approval
        result = desk.engine.run(proposal)
        assert result.status is Status.DONE
        assert result.message
        assert result.data is not None


def test_health_gives_fitting_advice(monkeypatch: pytest.MonkeyPatch) -> None:
    look = {
        "ram_used_percent": 95, "cpu_percent": 99, "hours_since_start": 300, "on_battery": True,
        "battery_percent": 9, "disks": [{"drive": "C:\\", "free_gb": 3, "used_percent": 97}],
    }  # fmt: skip
    monkeypatch.setattr(system, "overview", lambda: look)
    monkeypatch.setattr(system, "startup_apps", lambda: [{"name": "a", "on": True}] * 12)
    monkeypatch.setattr(windows, "security_state", lambda: {"firewall": "needs attention"})
    advice = " ".join(system.health()["advice"])
    for word in ("Memory", "processor", "C:\\", "restart", "12 apps", "firewall", "battery"):
        assert word in advice


def test_settings_pages_come_from_a_list(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(windows, "open_with_shell", opened.append)
    monkeypatch.setattr(windows, "app_windows", lambda: [(1, 2)])
    monkeypatch.setattr(windows, "exe_of", lambda _p: "C:\\Windows\\SystemSettings.exe")
    assert desk.do("settings.open", page="Storage").status is Status.DONE
    assert opened == ["ms-settings:storagesense"]
    with pytest.raises(PCControlError, match="these pages"):
        desk.plan("settings.open", page="ms-settings:recovery")


@pytest.fixture
def startup(desk: Desk) -> Iterator[tuple[Desk, str]]:
    """A startup list in an own registry key, so that the real one is never touched."""
    base = f"Software\\SAM-Test-{uuid.uuid4().hex}"
    switch = desk.engine.actions["settings.startup_app"]
    switch.run_path, switch.switch_path = f"{base}\\Run", f"{base}\\Approved"  # type: ignore[attr-defined]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{base}\\Run") as key:
        for name, value in (("Player", "C:\\p.exe"), ("Shield", "C:\\Norton\\n.exe"),
                            ("SecurityHealth", "C:\\s.exe")):  # fmt: skip
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    yield desk, f"{base}\\Approved"
    for path in (f"{base}\\Run", f"{base}\\Approved", base):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            continue


def test_a_startup_app_can_be_switched_off_and_on_again(startup: tuple[Desk, str]) -> None:
    desk, path = startup
    with pytest.raises(PCControlError, match="already on"):
        desk.plan("settings.startup_app", name="Player", on="yes")
    assert desk.plan("settings.startup_app", name="player", on="no").plan.risk is Risk.SENSITIVE
    assert desk.do("settings.startup_app", name="player", on="no").status is Status.DONE
    assert system._values(winreg.HKEY_CURRENT_USER, path)["Player"][0] == 3
    assert desk.do("settings.startup_app", name="Player", on="yes").status is Status.DONE
    assert system._values(winreg.HKEY_CURRENT_USER, path)["Player"][0] == 2


def test_protection_is_never_switched_off(startup: tuple[Desk, str]) -> None:
    desk, _ = startup
    for name in ("Shield", "SecurityHealth"):
        with pytest.raises(BlockedError, match="protects"):
            desk.plan("settings.startup_app", name=name, on="no")
    with pytest.raises(PCControlError, match="own account"):
        desk.plan("settings.startup_app", name="Unknown", on="no")
    with pytest.raises(PCControlError, match="yes or no"):
        desk.plan("settings.startup_app", name="Player", on="maybe")


# Apps

ANSWER = {
    "apps": [
        {"Name": "Notepad", "AppID": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"},
        {"Name": "Visual Studio Code", "AppID": "Microsoft.VisualStudioCode"},
        {"Name": "Python 3.12", "AppID": "C:\\Py312\\python.exe"},
        {"Name": "Python 3.14", "AppID": "C:\\Py314\\python.exe"},
        {"Name": "VLC", "AppID": "{6D809377-6AF0-444B-8957-A3773F02200E}\\VideoLAN\\vlc.exe"},
        {"Name": "Node.js website", "AppID": "https://nodejs.org/"},
        {"Name": "Manual", "AppID": "C:\\x\\index.html"},
        {"Name": "Uninstall Node.js", "AppID": "Microsoft.AutoGenerated.{1}"},
        {"Name": "Game", "AppID": "steam://rungameid/1"},
        {"Name": "", "AppID": "x"},
    ],
    "links": {"Visual Studio Code": "C:\\Code\\Code.exe"},
}


@pytest.fixture
def shop(desk: Desk) -> Desk:
    desk.pc.catalog._ask = lambda: ANSWER
    desk.allow(apps=frozenset({"notepad", "visual studio code", "game", "python 3.12"}))
    return desk


def test_the_start_menu_becomes_a_list_of_apps(shop: Desk) -> None:
    names = [a.name for a in shop.pc.catalog.all()]
    assert names == ["Game", "Notepad", "Python 3.12", "Python 3.14", "Visual Studio Code", "VLC"]
    assert shop.do("apps.list", name="python").data == [
        {"name": "Python 3.12", "allowed": True}, {"name": "Python 3.14", "allowed": False},
    ]  # fmt: skip
    assert apps.build_apps({}) == []


def test_finding_an_app_never_guesses(shop: Desk) -> None:
    find = shop.pc.catalog.find
    assert find("VS  Code").name == "Visual Studio Code"
    assert find("नोटपैड").name == "Notepad"
    with pytest.raises(PCControlError, match=r"Python 3\.12, Python 3\.14"):
        find("python")
    with pytest.raises(PCControlError, match="no app called"):
        find("Photoshop")


def test_the_program_of_an_app_is_recognized(shop: Desk) -> None:
    find = shop.pc.catalog.find
    store = "C:\\Program Files\\WindowsApps\\Microsoft.WindowsNotepad_11.2_x64__8we\\Notepad.exe"
    assert find("notepad").owns(store)
    assert find("vs code").owns("c:\\code\\CODE.EXE")
    assert find("vlc").owns("C:\\Program Files\\VideoLAN\\vlc.exe")
    assert not find("vlc").owns("C:\\Downloads\\othervlc.exe")
    assert not find("game").owns("C:\\x.exe")
    assert not find("vlc").owns("")


def test_only_allowed_apps_can_be_used(shop: Desk) -> None:
    for action in ("open", "close", "switch", "end"):
        with pytest.raises(NotAllowedError, match='app add "VLC"'):
            shop.plan(f"apps.{action}", name="vlc")


class Screen:
    """Windows of made-up programs."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.windows: dict[int, tuple[int, str]] = {}
        self.front = 0
        self.stubborn = False
        self.opened: list[str] = []
        monkeypatch.setattr(windows, "app_windows",
                            lambda: [(w, pid) for w, (pid, _) in self.windows.items()])  # fmt: skip
        monkeypatch.setattr(windows, "exe_of", lambda pid: next(
            (exe for p, exe in self.windows.values() if p == pid), ""))  # fmt: skip
        monkeypatch.setattr(windows, "ask_to_close", self.close)
        monkeypatch.setattr(windows, "open_with_shell", self.open)
        monkeypatch.setattr(windows, "bring_to_front", lambda w: setattr(self, "front", w))
        monkeypatch.setattr(windows, "front_window", lambda: self.front)
        monkeypatch.setattr(apps, "protected_reason", lambda _p: "")
        monkeypatch.setattr(apps, "_OPEN_WAIT_S", 0.3)
        monkeypatch.setattr(apps, "_CLOSE_WAIT_S", 0.3)

    def open(self, target: str) -> None:
        self.opened.append(target)
        if not self.stubborn and "VisualStudioCode" in target:
            self.windows[1] = (psutil.Process().pid, "C:\\Code\\Code.exe")

    def close(self, window: int) -> None:
        if not self.stubborn:
            del self.windows[window]


def test_open_switch_and_close(shop: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Screen(monkeypatch)
    with pytest.raises(PCControlError, match="not open"):
        shop.plan("apps.close", name="vs code")
    assert shop.do("apps.open", name="vs code").status is Status.DONE
    assert screen.opened == ["shell:AppsFolder\\Microsoft.VisualStudioCode"]
    assert shop.do("apps.running").data == [{"name": "Visual Studio Code", "windows": 1}]
    assert shop.do("apps.switch", name="vs code").status is Status.DONE
    assert shop.do("apps.close", name="vs code").status is Status.DONE
    assert screen.windows == {}


def test_what_did_not_work_is_not_called_done(shop: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Screen(monkeypatch)
    screen.stubborn = True
    assert shop.do("apps.open", name="vs code").status is not Status.DONE
    assert shop.do("apps.open", name="game").status is Status.UNCHECKED  # Its program is unknown.
    screen.windows[1] = (psutil.Process().pid, "C:\\Code\\Code.exe")
    result = shop.do("apps.close", name="vs code")
    assert result.status is Status.FAILED
    assert "save" in result.message
    monkeypatch.setattr(windows, "bring_to_front", lambda _w: None)
    assert shop.do("apps.switch", name="vs code").status is Status.FAILED


def test_force_is_a_separate_sensitive_action(shop: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Screen(monkeypatch)
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # noqa: S603
    try:
        screen.windows[1] = (program.pid, "C:\\Code\\Code.exe")
        proposal = shop.plan("apps.end", name="vs code")
        assert proposal.plan.risk is Risk.SENSITIVE
        assert "not saved is lost" in proposal.plan.warnings[0]
        assert shop.plan("apps.close", name="vs code").plan.risk is Risk.LOW
        monkeypatch.setattr(windows, "app_windows", lambda: (
            [(1, program.pid)] if program.poll() is None else []))  # fmt: skip
        assert shop.do("apps.end", name="vs code").status is Status.DONE
        assert program.wait(5) is not None
    finally:
        program.kill()


def test_windows_security_and_sam_itself_are_never_closed() -> None:
    for name in ("explorer.exe", "lsass.exe", "svchost.exe", "winlogon.exe", "MsMpEng.exe"):
        found = [p for p in psutil.process_iter(["name"]) if p.info["name"] == name]
        for process in found[:3]:
            assert apps.protected_reason(process), name
    assert "SAM" in apps.protected_reason(psutil.Process())


def test_a_protected_app_is_refused(shop: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Screen(monkeypatch)
    screen.windows[1] = (psutil.Process().pid, "C:\\Code\\Code.exe")
    monkeypatch.setattr(apps, "protected_reason", lambda _p: "Windows needs it")
    for action in ("apps.close", "apps.end"):
        with pytest.raises(BlockedError, match="Windows needs it"):
            shop.plan(action, name="vs code")


def test_real_windows_and_apps_can_be_listed() -> None:
    assert all(isinstance(w, int) and pid > 0 for w, pid in windows.app_windows())
    assert windows.exe_of(psutil.Process().pid).lower().endswith("python.exe")
    assert windows.exe_of(999_999_999) == ""
    assert isinstance(windows.is_admin(), bool)
    assert set(windows.security_state()) <= {"firewall", "antivirus"}
    assert len(apps.AppCatalog().all()) > 5
