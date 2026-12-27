"""Puts SAM on the desktop and in the Start menu, and takes it away again.

Everything belongs to the current user: no administrator rights, no service, nothing hidden.
Data, settings, and models are never touched here.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

import sam
from sam.core.errors import SamError
from sam.desktop.launcher import folder_of, read_state, source_version, write_state
from sam.desktop.shortcuts import ShortcutError, known_folder, make_shortcut

NAME = "SAM"
_ABOUT = "Samriddhi, your personal AI companion"
_UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SAM"


class InstallError(SamError):
    """SAM could not be installed or removed."""


def app_folder(home: Path) -> Path:
    return home / "app"


def shortcut_places() -> dict[str, Path]:
    return {name: known_folder(name) / f"{NAME}.lnk" for name in ("desktop", "start_menu")}


def windowed_python(home: Path) -> Path:
    """The Python of this SAM that opens no console window."""
    for python in (home / ".venv" / "Scripts" / "pythonw.exe",
                   Path(sys.executable).with_name("pythonw.exe")):  # fmt: skip
        if python.is_file():
            return python
    raise InstallError("pythonw.exe is missing. Please install Python 3.12 for Windows.")


def _same(a: Path, b: Path) -> bool:
    return b.is_file() and a.read_bytes() == b.read_bytes()


def write_launcher(home: Path) -> Path:
    """Copy the small starter and the icon. They stay in place when SAM is updated."""
    app, here = app_folder(home), Path(__file__).parent
    app.mkdir(parents=True, exist_ok=True)
    launcher = app / "launch.pyw"
    for source, target in ((here / "launcher.py", launcher), (here / "sam.ico", app / "SAM.ico")):
        if not _same(source, target):
            temporary = target.with_suffix(".new")
            shutil.copyfile(source, temporary)
            os.replace(temporary, target)
    return launcher


def _link(home: Path, place: Path, arguments: str = "") -> None:
    launcher = app_folder(home) / "launch.pyw"
    make_shortcut(
        place, windowed_python(home), f'"{launcher}"{arguments}', home,
        app_folder(home) / "SAM.ico", _ABOUT,
    )  # fmt: skip


def install(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Make the starter, the shortcuts, and the entry in the list of installed apps."""
    if not (home / "src" / "sam").is_dir() and not read_state(app_folder(home)):
        raise InstallError(f"There is no SAM in {home}.")
    write_launcher(home)
    real = places is None
    places = places or shortcut_places()
    for place in places.values():
        _link(home, place)
    if real:
        _register(home)
    return status(home, places=places)


def uninstall(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Remove what `install` made. Settings, memory, and models stay in the folder."""
    real = places is None
    places = dict(places or shortcut_places())
    if real:
        places["startup"] = known_folder("startup") / f"{NAME}.lnk"
        _unregister(home)
    kept = [str(p) for p in places.values() if p.exists() and not _is_ours(p, home)]
    for place in places.values():
        if str(place) not in kept:
            place.unlink(missing_ok=True)
    shutil.rmtree(app_folder(home), ignore_errors=True)
    return {
        "ok": True, "removed": "the shortcuts and the installed program files",
        "kept": [str(home / name) for name in ("config", "data", "backups")], "not_ours": kept,
    }  # fmt: skip


def _is_ours(place: Path, home: Path) -> bool:
    """Whether a shortcut starts this SAM. Another program may be called SAM, too."""
    launcher = str(app_folder(home) / "launch.pyw").casefold()
    data = place.read_bytes().decode("utf-16-le", "ignore") + place.read_bytes()[1:].decode(
        "utf-16-le", "ignore"
    )
    return launcher in data.casefold()


def status(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Describe the installation. Changes nothing."""
    app = app_folder(home)
    state = read_state(app)
    try:
        places = places or shortcut_places()
        shortcuts = {n: p.is_file() and _is_ours(p, home) for n, p in places.items()}
        at_login = login_shortcut().is_file()
    except ShortcutError:
        shortcuts, at_login = {}, False
    installed = folder_of(app, state.get("version"))
    return {
        "ok": True, "version": sam.__version__, "running_from": str(Path(sam.__file__).parent),
        "starter": (app / "launch.pyw").is_file(), "shortcuts": shortcuts,
        "opens_at_login": at_login,
        "installed_version": state.get("version") if installed else None,
        "previous_version": state.get("previous"), "failed_version": state.get("failed"),
        "source_version": source_version(home) or None,
    }  # fmt: skip


def install_from_source(home: Path) -> str:
    """Use a copy of the source code next to it, so that the program works without it."""
    version = source_version(home)
    if not version:
        raise InstallError("There is no source code here.")
    app = app_folder(home)
    target = app / "versions" / version
    temporary = target.with_name(f".{version}.new")
    shutil.rmtree(temporary, ignore_errors=True)
    shutil.copytree(
        home / "src" / "sam", temporary / "sam", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.rmtree(target, ignore_errors=True)
    os.replace(temporary, target)
    state = read_state(app)
    write_state(app, {"version": version, "previous": state.get("version") or None})
    return version


# Opening at login: a normal shortcut in the user's own folder, visible in the Task Manager.


def login_shortcut() -> Path:
    return known_folder("startup") / f"{NAME}.lnk"


def set_login(home: Path, on: bool) -> None:
    place = login_shortcut()
    if on:
        write_launcher(home)
        _link(home, place, " --at-login")
    elif place.is_file() and _is_ours(place, home):
        place.unlink()


# The entry under Settings > Apps > Installed apps


def _register(home: Path) -> None:
    import winreg

    start = f'"{windowed_python(home)}" "{app_folder(home) / "launch.pyw"}"'
    texts = {
        "DisplayName": "SAM (Samriddhi)", "DisplayVersion": sam.__version__,
        "DisplayIcon": str(app_folder(home) / "SAM.ico"), "InstallLocation": str(home),
        "UninstallString": f"{start} --uninstall", "Publisher": "SAM project",
        "Comments": _ABOUT,
    }  # fmt: skip
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY) as key:
        for name, text in texts.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, text)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1)


def _unregister(home: Path) -> None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY) as key:
            ours = winreg.QueryValueEx(key, "InstallLocation")[0] == str(home)
        if ours:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY)
    except FileNotFoundError:
        return
