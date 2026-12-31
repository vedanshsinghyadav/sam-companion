"""`sam app`: the window, its shortcuts, and updates."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sam.core.app import SamApp

EmitFn = Callable[..., None]


def add_app_subparser(subparsers: Any) -> None:
    parser = subparsers.add_parser("app", help="Open SAM's window, or install and update it.")
    commands = parser.add_subparsers(dest="app_command")
    commands.add_parser("open", help="Open the window (the same as `sam app`).")
    put = commands.add_parser("install", help="Make the icons on the desktop and in Start.")
    put.add_argument("--copy", action="store_true", help="Also copy this source code into app/.")
    commands.add_parser("uninstall", help="Remove the icons. Settings and notes stay.")
    commands.add_parser("status", help="Show how SAM is installed.")
    commands.add_parser("check", help="Ask GitHub for the newest version.")
    up = commands.add_parser("update", help="Download, check, and use the newest version.")
    up.add_argument("--file", type=Path, help="Use this package instead of downloading one.")
    commands.add_parser("rollback", help="Go back to the version before.")
    note = commands.add_parser("report", help="Write a report about problems. Sent to nobody.")
    note.add_argument("path", type=Path)


def _agreed(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"{question} Type yes: ").strip().casefold() == "yes"


def handle_app_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    from sam.desktop import install, update

    home, command = app.paths.root, args.app_command or "open"
    if command == "open":
        from sam.desktop.main import open_window

        return open_window(home)
    result: dict[str, Any]
    if command == "install":
        if args.copy:
            install.install_from_source(home)
        result = install.install(home)
    elif command == "uninstall":
        result = install.uninstall(home)
    elif command == "status":
        result = install.status(home)
    elif command == "check":
        release = update.look()
        result = {"ok": True, "newest": release.version, "newer_than_yours": release.is_newer,
                  "page": release.page}  # fmt: skip
    elif command == "update":
        package = args.file
        if package is None:
            release = update.look()
            if not release.is_newer:
                emit({"ok": True, "message": "You have the newest version."},
                     as_json=bool(args.as_json), title="SAM Update")  # fmt: skip
                return 0
            size = release.size / 2**20
            if not _agreed(f"Download and use version {release.version} ({size:.1f} MB)?"):
                raise update.UpdateError("Not updated: nobody said yes.")
            package = update.download(release, home)
        elif not _agreed(f"Use the package {package}? It runs with your rights."):
            raise update.UpdateError("Not updated: nobody said yes.")
        result = {"ok": True, "version": update.use_package(package, home),
                  "next": "Close SAM and open her again."}  # fmt: skip
    elif command == "rollback":
        result = {"ok": True, "version": update.go_back(home),
                  "next": "Close SAM and open her again."}  # fmt: skip
    else:
        from sam.desktop.health import report

        args.path.write_text(report(app), encoding="utf-8")
        result = {"ok": True, "report": str(args.path), "note": "Read it before you share it."}
    emit(result, as_json=bool(args.as_json), title="SAM App")
    return 0
