"""Opens the window. Started by `app/launch.pyw` or `sam app`."""

from __future__ import annotations

import argparse
import logging
import subprocess  # nosec B404  # Only starts SAM's own launcher again.
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger("sam.desktop")


def main(home: Path, arguments: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(prog="SAM")
    parser.add_argument("--at-login", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--self-test", metavar="CONFIG", help=argparse.SUPPRESS)
    options = parser.parse_args(list(arguments))
    if options.self_test is not None:
        return self_test(Path(options.self_test))
    if options.uninstall:
        return _uninstall(home)
    return open_window(home, at_login=options.at_login)


def open_window(home: Path, *, at_login: bool = False) -> int:
    from sam.desktop import native

    one = native.OneWindow(home)
    if not one.is_first:
        one.call_first()
        one.close()
        return 0
    native.be_sharp()
    from sam.desktop.health import CrashGuard
    from sam.desktop.install import refresh_entry
    from sam.desktop.update import confirm_start
    from sam.desktop.window import ControlCenter

    guard = CrashGuard(home / "data")
    careful = guard.begin()
    try:
        window = ControlCenter(home, was_called=one.was_called, safe=careful, minimized=at_login)
    except Exception as exc:
        logger.exception("The window did not open.")
        native.say("SAM", f"SAM could not open her window.\n\n{type(exc).__name__}: {exc}")
        one.close()
        return 1

    def settled() -> None:
        if guard.settle():
            confirm_start(home)
            refresh_entry(home)

    window.on_tick = settled
    window.run_window()
    guard.end()
    confirm_start(home)
    one.close()
    if window.restart:
        start_again(home)
    return 0


def start_again(home: Path) -> None:
    from sam.desktop.install import windowed_python

    launcher = home / "app" / "launch.pyw"
    flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(  # noqa: S603  # nosec B603
        [str(windowed_python(home)), str(launcher)], cwd=home, creationflags=flags, close_fds=True
    )


def _uninstall(home: Path) -> int:
    """Used by the list of installed apps in Windows."""
    import ctypes

    from sam.desktop.install import InstallError, uninstall
    from sam.desktop.native import say

    question = (
        "Remove SAM from the desktop and the Start menu?\n\nYour settings, notes, and models stay "
        f"in\n{home}\nYou can delete that folder yourself."
    )
    if ctypes.WinDLL("user32.dll", winmode=0x800).MessageBoxW(None, question, "SAM", 0x24) != 6:
        return 1
    try:
        done = uninstall(home)
    except InstallError as exc:
        say("SAM", str(exc))
        return 1
    if done["in_use"]:
        say("SAM", "SAM is removed. These files were in use and are still there:\n\n"
            + "\n".join(done["in_use"]))  # fmt: skip
    return 0


def self_test(config: Path) -> int:
    """Start this version in an empty folder with a copy of the settings, and end it again.

    Run before an update is used, in a process of its own. Opens no window and no device.
    """
    import shutil

    from sam.core.config import ConfigManager
    from sam.desktop.pages import PAGES
    from sam.desktop.service import SamService

    with tempfile.TemporaryDirectory(prefix="sam-test-") as folder:
        home = Path(folder)
        if config.is_file():
            (home / "config").mkdir()
            shutil.copyfile(config, home / "config" / "local_config.json")
            if (usual := config.with_name("default_config.json")).is_file():
                shutil.copyfile(usual, home / "config" / usual.name)
        service = SamService(home)
        manager: ConfigManager = service.app.config_manager
        if manager.load(recover=True).recovered:
            print("this version cannot read the settings", file=sys.stderr)
            return 3
        health = service.open()
        service.close()
        logging.shutdown()  # The log file must be free before the folder goes.
        return 0 if health["ok"] and PAGES else 4
