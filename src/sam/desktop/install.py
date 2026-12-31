"""Puts SAM on the desktop and in the Start menu, and takes it away again.

Everything belongs to the current user: no administrator rights, no service, nothing hidden.
Data, settings, and models are never touched here.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Container
from contextlib import suppress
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


def _is_sams(app: Path) -> bool:
    """Whether the folder `app` was made by SAM. Other programs use this name, too."""
    launcher = app / "launch.pyw"
    if launcher.is_file():
        return b"Starts SAM's window." in launcher.read_bytes()[:200]
    return isinstance(read_state(app).get("version"), str)


def check_home(home: Path) -> None:
    """Refuse a folder without a SAM, or where another program uses the name `app`."""
    app = app_folder(home)
    source = (home / "src" / "sam" / "__init__.py").is_file()
    if not source and not isinstance(read_state(app).get("version"), str):
        raise InstallError(f"There is no SAM in {home}.")
    if (app / "launch.pyw").is_file() and not _is_sams(app):
        raise InstallError(f"Another program already uses the folder {app}.")


def _same(a: Path, b: Path) -> bool:
    return b.is_file() and a.read_bytes() == b.read_bytes()


def write_launcher(home: Path) -> Path:
    """Copy the small starter and the icon. They stay in place when SAM is updated."""
    app, here = app_folder(home), Path(__file__).parent
    launcher = app / "launch.pyw"
    check_home(home)
    app.mkdir(parents=True, exist_ok=True)
    for source, target in ((here / "launcher.py", launcher), (here / "sam.ico", app / "SAM.ico")):
        if not _same(source, target):
            temporary = target.with_suffix(".new")
            shutil.copyfile(source, temporary)
            os.replace(temporary, target)
    return launcher


def _check_place(home: Path, place: Path) -> None:
    """A shortcut that belongs to something else stays. One of a moved SAM may be replaced."""
    if not place.is_file() or _is_ours(place, home):
        return
    found = re.search(r'"([^"\0]{1,400}\\app\\launch\.pyw)"', _words(place))
    if found is None:
        raise InstallError(
            f"There is already something else called SAM: {place}. Please rename it first."
        )
    if Path(found[1]).is_file():
        raise InstallError(
            f"{place} opens another SAM, in {Path(found[1]).parents[1]}. "
            "Uninstall that one first, or delete the shortcut."
        )


def _link(home: Path, place: Path, arguments: str = "") -> None:
    launcher = app_folder(home) / "launch.pyw"
    make_shortcut(
        place, windowed_python(home), f'"{launcher}"{arguments}', home,
        app_folder(home) / "SAM.ico", _ABOUT,
    )  # fmt: skip


def install(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Make the starter, the shortcuts, and the entry in the list of installed apps."""
    check_home(home)
    real = places is None
    places = places or shortcut_places()
    for place in places.values():
        _check_place(home, place)
    write_launcher(home)
    for place in places.values():
        _link(home, place)
    if real:
        _register(home)
    return status(home, places=places)


def uninstall(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Remove what `install` made. Settings, memory, and models stay in the folder."""
    app = app_folder(home)
    if app.exists() and not _is_sams(app):
        raise InstallError(f"The folder {app} is not from SAM, so nothing was removed.")
    real = places is None
    places = dict(places or shortcut_places())
    if real:
        places["startup"] = known_folder("startup") / f"{NAME}.lnk"
        _unregister(home)
    kept = [str(p) for p in places.values() if p.exists() and not _is_ours(p, home)]
    for place in places.values():
        if str(place) not in kept:
            with suppress(OSError):
                place.unlink(missing_ok=True)
    _remove_program(app)
    still = [p for p in (*places.values(), *_program_files(app)) if p.exists()]
    return {
        "ok": True, "removed": "the shortcuts and the installed program files",
        "in_use": [str(p) for p in still if str(p) not in kept],
        "kept": [str(home / name) for name in ("config", "data", "backups")], "not_ours": kept,
    }  # fmt: skip


def _program_files(app: Path) -> list[Path]:
    names = ("launch.pyw", "launch.new", "SAM.ico", "SAM.new", "current.json")
    return [*(app / name for name in names), *app.glob("current.json.*tmp")]


def remove_versions(app: Path, keep: Container[str | None] = ()) -> None:
    """Remove downloads and installed versions, by name. Files of somebody else stay."""
    versions, downloads = app / "versions", app / "downloads"
    for folder in versions.iterdir() if versions.is_dir() else ():
        made = re.fullmatch(r"\d+\.\d+\.\d+|\.\d+\.\d+\.\d+\.new", folder.name)
        if made and folder.name not in keep:
            shutil.rmtree(folder / "sam", ignore_errors=True)
            _remove_empty(folder)
    for package in downloads.glob("sam_companion-*.whl"):
        with suppress(OSError):
            package.unlink()
    _remove_empty(downloads)


def _remove_program(app: Path) -> None:
    """Remove the files that SAM put there. One that is in use stays, and the rest still goes."""
    remove_versions(app)
    for path in _program_files(app):
        with suppress(OSError):
            path.unlink(missing_ok=True)
    _remove_empty(app / "versions")
    _remove_empty(app)


def _remove_empty(folder: Path) -> None:
    with suppress(OSError):  # Not empty, or not there.
        folder.rmdir()


def _words(place: Path) -> str:
    """The readable text in a shortcut."""
    data = place.read_bytes()
    return (data.decode("utf-16-le", "ignore") + data[1:].decode("utf-16-le", "ignore")).casefold()


def _is_ours(place: Path, home: Path) -> bool:
    """Whether a shortcut starts this SAM. Another program may be called SAM, too."""
    return str(app_folder(home) / "launch.pyw").casefold() in _words(place)


def status(home: Path, *, places: dict[str, Path] | None = None) -> dict[str, Any]:
    """Describe the installation. Changes nothing."""
    app = app_folder(home)
    state = read_state(app)
    try:
        places = places or shortcut_places()
        shortcuts = {n: p.is_file() and _is_ours(p, home) for n, p in places.items()}
        at_login = login_shortcut().is_file() and _is_ours(login_shortcut(), home)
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
    before = state.get("version") or None
    if before == version:
        before = state.get("previous")
    write_state(app, {"version": version, "previous": before})
    return version


# Opening at login: a normal shortcut in the user's own folder, visible in the Task Manager.


def login_shortcut() -> Path:
    return known_folder("startup") / f"{NAME}.lnk"


def set_login(home: Path, on: bool) -> None:
    place = login_shortcut()
    if on:
        _check_place(home, place)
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


def refresh_entry(home: Path) -> None:
    """After an update, the list of installed apps shows the version that is used now."""
    import winreg

    access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
    with (
        suppress(OSError),  # Not installed, or an entry without these values.
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY, 0, access) as key,
    ):
        ours = winreg.QueryValueEx(key, "InstallLocation")[0] == str(home)
        if ours and winreg.QueryValueEx(key, "DisplayVersion")[0] != sam.__version__:
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, sam.__version__)


def _unregister(home: Path) -> None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY) as key:
            ours = winreg.QueryValueEx(key, "InstallLocation")[0] == str(home)
        if ours:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY)
    except FileNotFoundError:
        return
