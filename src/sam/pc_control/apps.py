"""Find, open, switch, and close apps. Only the ones the user allowed, never by force unasked.

With the setting `open_apps: any`, every installed app may be opened, but not closed.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import psutil

from sam.pc_control import windows
from sam.pc_control.errors import BlockedError, NotAllowedError, PCControlError, UncertainError
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.system import is_security_software

_KEEP_S = 300.0
_OPEN_WAIT_S = 20.0
_CLOSE_WAIT_S = 6.0
_NOT_AN_APP = re.compile(r"https?://|.*\.(?:html?|txt|url|chm|pdf)\Z", re.I)
_UNINSTALL = re.compile(r"\b(?:uninstall|remove|reset preferences)\b", re.I)
_KNOWN_FOLDER = re.compile(r"\{[0-9A-F-]{36}\}\\", re.I)
ALIASES = {
    "note pad": "notepad", "node pad": "notepad", "mode pad": "notepad", "notecad": "notepad",
    "visual code": "visual studio code", "vs code": "visual studio code",
    "vscode": "visual studio code", "code": "visual studio code",
    "chrome": "google chrome", "edge": "microsoft edge", "calc": "calculator",
    "explorer": "file explorer", "vlc": "vlc media player", "ms word": "word",
    "microsoft word": "word", "microsoft excel": "excel", "ms excel": "excel",
    "microsoft powerpoint": "powerpoint", "powershell": "windows powershell",
    "cmd": "command prompt", "store": "microsoft store",
    "opera gx": "opera gx browser", "opera.gx": "opera gx browser",
    "नोटपैड": "notepad", "नोट पैड": "notepad", "कैलकुलेटर": "calculator", "क्रोम": "google chrome",
    "एज": "microsoft edge", "वीएस कोड": "visual studio code", "वी एस कोड": "visual studio code",
    "वर्ड": "word", "एक्सेल": "excel", "पावरपॉइंट": "powerpoint", "स्पॉटिफाई": "spotify",
    "डिस्कॉर्ड": "discord", "स्टीम": "steam", "सेटिंग्स": "settings", "सेटिंग": "settings",
    "कैमरा": "camera",
}  # fmt: skip
# Windows needs these, or they protect the computer. They are never closed.
_SYSTEM = frozenset(
    ("system", "registry", "memory compression", "secure system", "smss.exe", "csrss.exe",
     "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe",
     "fontdrvhost.exe", "dwm.exe", "explorer.exe", "sihost.exe", "ctfmon.exe", "taskhostw.exe",
     "runtimebroker.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
     "searchhost.exe", "applicationframehost.exe", "textinputhost.exe", "audiodg.exe",
     "conhost.exe", "dllhost.exe", "wudfhost.exe", "spoolsv.exe", "wmiprvse.exe",
     "msmpeng.exe", "mpdefendercoreservice.exe", "nissrv.exe", "securityhealthservice.exe",
     "securityhealthsystray.exe", "sechealthui.exe", "smartscreen.exe", "mssense.exe")
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class App:
    name: str
    app_id: str
    hint: str = ""  # How the path of its program ends, or the folder of a Store app.

    def owns(self, exe: str) -> bool:
        exe = exe.lower()
        if not self.hint or not exe:
            return False
        if "!" in self.app_id:
            return f"\\{self.hint}_" in exe
        return exe.endswith("\\" + self.hint) or exe == self.hint


def build_apps(answer: Mapping[str, object]) -> list[App]:
    """Turn the answer of Windows into apps. Web links, manuals, and uninstallers are left out."""
    links = answer.get("links")
    pairs = links.items() if isinstance(links, dict) else ()
    targets = {str(name).casefold(): str(target) for name, target in pairs}
    found: dict[str, App] = {}
    listed = answer.get("apps")
    for item in listed if isinstance(listed, list) else []:
        name, app_id = str(item.get("Name", "")).strip(), str(item.get("AppID", ""))
        target = targets.get(name.casefold(), "")
        if (
            not name
            or _NOT_AN_APP.match(app_id)
            or _NOT_AN_APP.match(target)
            or _UNINSTALL.search(name)
        ):
            continue
        if "!" in app_id:
            hint = app_id.split("_")[0]
        elif re.match(r"(?:[A-Za-z]:|\{[0-9A-Fa-f-]{36}\})\\", app_id):
            hint = _KNOWN_FOLDER.sub("", app_id)
        else:
            hint = target
        if hint and "!" not in app_id and not hint.lower().endswith(".exe"):
            hint = ""
        found.setdefault(name.casefold(), App(name, app_id, hint.lower()))
    return sorted(found.values(), key=lambda app: app.name.casefold())


class AppCatalog:
    """Asks Windows only when needed, and keeps the answer for some minutes."""

    def __init__(self, ask: Callable[[], Mapping[str, object]] = windows.start_menu) -> None:
        self._ask = ask
        self._apps: list[App] = []
        self._until = 0.0

    def all(self) -> list[App]:
        if time.monotonic() >= self._until:
            self._apps = build_apps(self._ask())
            self._until = time.monotonic() + _KEEP_S
        return self._apps

    def find(self, name: str) -> App:
        """Return the one app that is meant. Never guesses between several."""
        said = " ".join(name.casefold().split())
        words = tuple(dict.fromkeys((ALIASES.get(said, said), said)))
        apps = self.all()
        tests: tuple[Callable[[str, str], bool], ...] = (
            lambda n, wanted: n == wanted,
            lambda n, wanted: n.startswith(wanted + " "),
            lambda n, wanted: f" {wanted} " in f" {n} ",
        )
        for test in tests:
            hits = [app for app in apps if any(test(app.name.casefold(), w) for w in words)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                names = ", ".join(app.name for app in hits[:6])
                raise PCControlError(f"Which one do you mean: {names}?")
        raise PCControlError(f"I found no app called '{name.strip()[:60]}'.")


def _windows_of(app: App) -> list[tuple[int, int]]:
    return [(w, pid) for w, pid in windows.app_windows() if app.owns(windows.exe_of(pid))]


def _wait(test: Callable[[], bool], seconds: float, ctx: Context) -> bool:
    deadline = time.monotonic() + seconds
    while not test():
        if time.monotonic() >= deadline:
            return False
        ctx.check_cancelled()
        time.sleep(0.15)
    return True


class _AppAction(Action):
    permission = "apps"

    def __init__(self, catalog: AppCatalog) -> None:
        self.catalog = catalog

    def allowed(self, ctx: Context, name: str) -> App:
        app = self.catalog.find(name)
        if app.name.casefold() not in ctx.policy.apps:
            raise NotAllowedError(
                f"{app.name} is not on your list of allowed apps. You can add it with: "
                f'sam pc app add "{app.name}"'
            )
        return app


class ListApps(_AppAction):
    id = "apps.list"
    about = "installed apps"
    params = {"name": "optional: part of the name"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the installed apps", "Start menu")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        part = plan.params.get("name", "").strip().casefold()
        found = [
            {"name": a.name, "allowed": a.name.casefold() in ctx.policy.apps}
            for a in self.catalog.all()
            if part in a.name.casefold()
        ]
        names = ", ".join(str(a["name"]) for a in found[:15])
        more = f", and {len(found) - 15} more" if len(found) > 15 else ""
        return Done(f"{len(found)} apps: {names}{more}." if found else "I found none.", found)


class RunningApps(_AppAction):
    id = "apps.running"
    about = "apps that have a window open"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the open apps", "windows on the screen")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        apps, names = self.catalog.all(), {}
        for _, pid in windows.app_windows():
            exe = windows.exe_of(pid)
            owner = next((a.name for a in apps if a.owns(exe)), os.path.basename(exe))
            if owner:
                names[owner] = names.get(owner, 0) + 1
        data = [{"name": n, "windows": c} for n, c in sorted(names.items())]
        return Done(f"Open: {', '.join(names) or 'nothing'}.", data)


class OpenApp(_AppAction):
    id = "apps.open"
    about = "open an allowed app"
    params = {"name": "name of the app"}

    def allowed(self, ctx: Context, name: str) -> App:
        return self.catalog.find(name) if ctx.policy.opens_any_app else super().allowed(ctx, name)

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        app = self.allowed(ctx, params["name"])
        return self.plan(
            params, f"Open {app.name}", app.name, Risk.LOW,
            changes=(f"{app.name} starts, or shows another window",),
            state=[app.app_id, app.hint], undo="close the app",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        app = self.catalog.find(plan.target)
        windows.open_with_shell(f"shell:AppsFolder\\{app.app_id}")
        return Done(f"I opened {app.name}.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        app = self.catalog.find(plan.target)
        if not app.hint:
            return Check(None, f"Windows was asked to open {app.name}; I can't see its window")
        if _wait(lambda: bool(_windows_of(app)), _OPEN_WAIT_S, ctx):
            return Check(True, f"a window of {app.name} is open")
        return Check(None, f"no window of {app.name} appeared within {_OPEN_WAIT_S:.0f} seconds")


class SwitchApp(_AppAction):
    id = "apps.switch"
    about = "bring an open app to the front"
    params = {"name": "name of the app"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        app = self.allowed(ctx, params["name"])
        if not _windows_of(app):
            raise PCControlError(f"{app.name} is not open.")
        return self.plan(
            params, f"Bring {app.name} to the front", app.name, Risk.LOW,
            state=app.app_id, undo="switch back yourself",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        for window, _ in _windows_of(self.catalog.find(plan.target))[:1]:
            windows.bring_to_front(window)
        return Done(f"{plan.target} is in front now.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        app = self.catalog.find(plan.target)

        def in_front() -> bool:
            return windows.front_window() in [w for w, _ in _windows_of(app)]

        worked = _wait(in_front, 2.0, ctx)
        return Check(
            worked, "it is in front" if worked else f"Windows kept {app.name} in the background."
        )


def protected_reason(process: psutil.Process) -> str:
    """Say why a process must not be closed, or return ""."""
    try:
        name, exe, user = process.name().lower(), process.exe(), process.username()
        mine = psutil.Process()
        if user != mine.username():
            return "it belongs to Windows or another user"
        if process.pid in {mine.pid, *(p.pid for p in mine.parents())}:
            return "SAM itself runs in it"
    except (psutil.Error, OSError):
        return "Windows does not let me look at it"
    if name in _SYSTEM:
        return "Windows needs it"
    return "it protects your computer" if is_security_software(f"{name} {exe}") else ""


def _processes(pids: Iterable[int]) -> list[psutil.Process]:
    found = []
    for pid in sorted(set(pids)):
        try:
            found.append(psutil.Process(pid))
        except psutil.Error:
            continue
    return found


class CloseApp(_AppAction):
    id = "apps.close"
    about = "close an allowed app, like a click on X"
    params = {"name": "name of the app"}
    force = False

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        app = self.allowed(ctx, params["name"])
        open_windows = _windows_of(app)
        if not open_windows:
            raise PCControlError(f"{app.name} is not open.")
        processes = _processes(pid for _, pid in open_windows)
        for process in processes:
            if reason := protected_reason(process):
                raise BlockedError(f"I don't close {app.name}: {reason}.")
        state = [[p.pid, p.create_time()] for p in processes]
        if self.force:
            return self.plan(
                params, f"End {app.name} by force", app.name, Risk.SENSITIVE,
                changes=tuple(f"end {p.name()} (process {p.pid})" for p in processes),
                state=state, warnings=("Everything that is not saved is lost.",),
            )  # fmt: skip
        return self.plan(
            params, f"Close {app.name}", app.name, Risk.LOW,
            changes=(f"{len(open_windows)} window(s) of {app.name} close",),
            state=[state, sorted(w for w, _ in open_windows)], undo="open the app again",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        for window in plan.state[1]:
            windows.ask_to_close(window)
        return Done(f"I closed {plan.target}.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        app = self.catalog.find(plan.target)
        if _wait(lambda: not _windows_of(app), _CLOSE_WAIT_S, ctx):
            return Check(True, "its windows are gone")
        return Check(False, f"{app.name} is still open. It may be asking whether to save.")


class EndApp(CloseApp):
    id = "apps.end"
    about = "end an allowed app that does not react, by force"
    force = True

    def execute(self, ctx: Context, plan: Plan) -> Done:
        targets = []
        for pid, created in plan.state:
            for process in _processes([pid]):
                if process.create_time() == created and not protected_reason(process):
                    process.terminate()
                    targets.append(process)
        _, alive = psutil.wait_procs(targets, timeout=5)
        if alive:
            raise UncertainError(f"{plan.target} may still be ending. Please look yourself.")
        return Done(f"I ended {plan.target}.")


ACTIONS = (ListApps, RunningApps, OpenApp, SwitchApp, CloseApp, EndApp)
