"""Starts SAM's window. `sam app install` copies this file to `app/launch.pyw`.

It needs only Python itself, because it must also work if the newest version of SAM does not:
a new version that never gets its window open is replaced by the one before.
"""

import json
import os
import re
import sys
from pathlib import Path

TRIES = 2


def version_key(text):
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def read_state(app):
    try:
        state = json.loads((app / "current.json").read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(app, state):
    temporary = app / "current.json.tmp"
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temporary, app / "current.json")


def folder_of(app, version):
    """Where a version is installed, or None. A version never contains a path."""
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return None
    folder = app / "versions" / version
    return folder if (folder / "sam" / "__init__.py").is_file() else None


def source_version(home):
    """The version of the source code next to this folder, or an empty text."""
    try:
        text = (home / "src" / "sam" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    found = re.search(r'__version__ = "(\d+\.\d+\.\d+)"', text)
    return found[1] if found else ""


def choose(home):
    """Return the folder to load SAM from, and count the tries of a new version."""
    app = home / "app"
    state = read_state(app)
    if state.get("trial"):
        if state.get("tries", 0) >= TRIES and folder_of(app, state.get("previous")):
            state = {"version": state["previous"], "failed": state.get("version")}
        elif state.get("tries", 0) >= TRIES and source_version(home):
            state = {"version": "", "failed": state.get("version")}
        else:
            state["tries"] = state.get("tries", 0) + 1
        write_state(app, state)
    installed = folder_of(app, state.get("version"))
    source = source_version(home)
    # Without a better installed version, the source code counts. That suits developers.
    newer = source and (
        installed is None or version_key(source) > version_key(str(state.get("version")))
    )
    if newer and not state.get("chosen"):
        return home / "src"
    return installed or (home / "src" if source else None)


def main():
    home = Path(__file__).resolve().parent.parent
    folder = choose(home)
    if folder is None:
        raise RuntimeError(f"There is no SAM in {home}. Please install it again.")
    sys.path.insert(0, str(folder))
    from sam.desktop.main import main as start

    return start(home, sys.argv[1:])


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None, f"SAM could not start.\n\n{type(exc).__name__}: {exc}", "SAM", 0x10
        )
        code = 1
    sys.exit(code)
