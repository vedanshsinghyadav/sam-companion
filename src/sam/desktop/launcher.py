"""Starts SAM's window. `sam app install` copies this file to `app/launch.pyw`.

It needs only Python itself, because it must also work if the newest version of SAM does not:
a new version that never gets its window open is replaced by the one before.
"""

import hashlib
import json
import os
import re
import sys
import time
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
    temporary = app / f"current.json.{os.getpid()}.tmp"  # Two starts may write at once.
    try:
        temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
        for wait in (0.02, 0.05, 0.1, 0.2, 0):
            try:
                os.replace(temporary, app / "current.json")
                break
            except PermissionError:  # Another start, or a virus scanner, holds it just now.
                if not wait:
                    raise
                time.sleep(wait)
    finally:
        temporary.unlink(missing_ok=True)


def signal_name(home):
    """The name under which an open window can be found and called, one per SAM folder."""
    key = hashlib.sha256(str(home.resolve()).casefold().encode()).hexdigest()[:24]
    return rf"Local\SAM-{key}-show"


def window_is_open(home):
    import ctypes

    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    kernel.OpenEventW.restype = ctypes.c_void_p
    kernel.OpenEventW.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    signal = kernel.OpenEventW(0x00100000, 0, signal_name(home))  # Only to look at it.
    if signal:
        kernel.CloseHandle(signal)
    return bool(signal)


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


def runs_source(home, state):
    """Whether the source code is used and not an installed version. That suits developers."""
    source = version_key(source_version(home))
    if not source:
        return False
    if folder_of(home / "app", state.get("version")) is None:
        return True
    # Whoever went back from this source code gets it again only when it is newer than then.
    left = version_key(str(state.get("chosen", "")))
    return source > version_key(state["version"]) and source > left


def _before(home, state):
    """What to use instead of a new version that does not start, or None."""
    if folder_of(home / "app", state.get("previous")):
        kept = {"chosen": state["chosen"]} if "chosen" in state else {}
        return {"version": state["previous"], "failed": state.get("version"), **kept}
    if source_version(home):
        return {"version": "", "failed": state.get("version")}
    return None


def choose(home, count=True):
    """Return the folder to load SAM from, and count the tries of a new version."""
    app = home / "app"
    state = read_state(app)
    if state.get("trial"):
        tries = state.get("tries", 0)
        before = _before(home, state)
        if tries >= TRIES and before:
            state, changed = before, True
        else:
            state, changed = {**state, "tries": tries + 1}, False
        if count:
            try:
                write_state(app, state)
            except OSError:
                now = read_state(app)
                if now.get("tries", 0) > tries:  # Another start was faster and counted.
                    state = now
                elif before and not changed:
                    state = before  # A try that is not counted could go on for ever.
    if runs_source(home, state):
        return home / "src"
    return folder_of(app, state.get("version"))


def main():
    home, words = Path(__file__).resolve().parent.parent, sys.argv[1:]
    terminal = words[:1] == ["--terminal"]
    # Only a start that opens the window can show whether a new version works.
    opens = words[1:] in (["app"], ["app", "open"]) if terminal else "--uninstall" not in words
    folder = choose(home, opens and not window_is_open(home))
    state = read_state(home / "app")
    if words == ["--terminal", "app", "rollback"] and state.get("trial"):
        # The new version may not even start, so the one before does this.
        before = _before(home, state) or {}
        folder = folder_of(home / "app", before.get("version")) or (
            home / "src" if before else folder
        )
    if folder is None:
        raise RuntimeError(f"There is no SAM in {home}. Please install it again.")
    sys.path.insert(0, str(folder))
    if terminal:
        from sam.cli.main import main as command

        return command(words[1:])
    from sam.desktop.main import main as start

    return start(home, words)


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:
        if sys.argv[1:2] == ["--terminal"]:
            raise
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None, f"SAM could not start.\n\n{type(exc).__name__}: {exc}", "SAM", 0x10
        )
        code = 1
    sys.exit(code)
