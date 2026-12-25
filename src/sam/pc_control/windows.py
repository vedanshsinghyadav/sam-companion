"""The few Windows calls that PC control needs. Libraries are loaded from System32 only."""

from __future__ import annotations

import ctypes
import os

# Fixed program from System32, fixed script, no shell, read-only.
import subprocess  # nosec B404
import sys
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil

from sam.pc_control.errors import PCControlError

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("PC control works on Windows only.")

_SYSTEM32 = 0x800
_user32 = ctypes.WinDLL("user32", winmode=_SYSTEM32, use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", winmode=_SYSTEM32, use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", winmode=_SYSTEM32)
_ole32 = ctypes.WinDLL("ole32", winmode=_SYSTEM32)

_ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_WM_CLOSE = 0x0010
_SW_RESTORE = 9
_GW_OWNER = 4
_DWMWA_CLOAKED = 14

_user32.EnumWindows.argtypes = (_ENUM_PROC, wintypes.LPARAM)
_user32.EnumChildWindows.argtypes = (wintypes.HWND, _ENUM_PROC, wintypes.LPARAM)
_user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
_user32.GetWindow.restype = wintypes.HWND
_user32.IsWindowVisible.argtypes = _user32.IsIconic.argtypes = (wintypes.HWND,)
_user32.GetWindowTextLengthW.argtypes = _user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
_user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

_FOLDERS = {
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
}


def is_admin() -> bool:
    return bool(_shell32.IsUserAnAdmin())


def known_folder(name: str) -> Path | None:
    """Return the real place of "downloads", "documents", "desktop", or "pictures"."""
    guid = _FOLDERS.get(name.strip().lower())
    if guid is None:
        return None
    raw = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le)
    found = ctypes.c_wchar_p()
    _shell32.SHGetKnownFolderPath.argtypes = (
        ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p),
    )  # fmt: skip
    if _shell32.SHGetKnownFolderPath(ctypes.byref(raw), 0, None, ctypes.byref(found)) != 0:
        return None
    path = found.value
    _ole32.CoTaskMemFree(found)
    return Path(path) if path else None


# Windows on the screen


def _process_of(window: int) -> int:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def _class_of(window: int) -> str:
    text = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(window, text, 128)
    return text.value


def app_windows() -> list[tuple[int, int]]:
    """Return (window, process id) of each visible app window. Titles are not read."""
    found: list[tuple[int, int]] = []
    dwmapi = ctypes.WinDLL("dwmapi", winmode=_SYSTEM32)

    def add(window: int, _: int) -> bool:
        if (
            not _user32.IsWindowVisible(window)
            or _user32.GetWindow(window, _GW_OWNER)
            or not _user32.GetWindowTextLengthW(window)
        ):
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(window), _DWMWA_CLOAKED, ctypes.byref(cloaked), 4
        )
        if cloaked.value and not _user32.IsIconic(window):
            return True
        pid = _process_of(window)
        if _class_of(window) == "ApplicationFrameWindow":  # A Store app inside a frame.
            inner: list[int] = []

            def child(handle: int, _: int) -> bool:
                if _class_of(handle) == "Windows.UI.Core.CoreWindow":
                    inner.append(_process_of(handle))
                return True

            _user32.EnumChildWindows(window, _ENUM_PROC(child), 0)
            pid = inner[0] if inner else pid
        found.append((window, pid))
        return True

    _user32.EnumWindows(_ENUM_PROC(add), 0)
    return found


def ask_to_close(window: int) -> None:
    """Like a click on X: the program may still ask whether to save."""
    if not _user32.PostMessageW(window, _WM_CLOSE, 0, 0):
        raise ctypes.WinError(ctypes.get_last_error())


def bring_to_front(window: int) -> None:
    if _user32.IsIconic(window):
        _user32.ShowWindow(window, _SW_RESTORE)
    _user32.SetForegroundWindow(window)


def front_window() -> int:
    return int(_user32.GetForegroundWindow() or 0)


def open_with_shell(target: str) -> None:
    """Open an app or address the way a double click does. `target` is never user text."""
    os.startfile(target)  # noqa: S606  # nosec B606


# Recycle Bin


class _FileOperation(ctypes.Structure):
    _fields_ = (
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    )


def recycle(path: Path) -> None:
    """Move one file or folder to the Recycle Bin.

    Where there is no Recycle Bin, Windows itself asks before it deletes anything for good.
    """
    names = ctypes.create_unicode_buffer(str(path) + "\0")  # Ends with two zeros.
    # Undo possible, no "are you sure", no error window, but warn before a real delete.
    flags = 0x0040 | 0x0010 | 0x0400 | 0x0004 | 0x4000
    operation = _FileOperation(None, 3, ctypes.addressof(names), None, flags, False, None, None)
    code = _shell32.SHFileOperationW(ctypes.byref(operation))
    if code or operation.fAnyOperationsAborted:
        raise PCControlError("Windows did not move it to the Recycle Bin.")


# Protection and processes


def security_state() -> dict[str, str]:
    """Ask Windows Security how the firewall and the antivirus are. Changes nothing."""
    try:
        wsc = ctypes.WinDLL("wscapi", winmode=_SYSTEM32)
    except OSError:
        return {}
    words = {0: "on", 1: "not monitored", 2: "needs attention", 3: "snoozed"}
    state = {}
    for name, provider in (("firewall", 1), ("antivirus", 4)):
        health = ctypes.c_int()
        code = wsc.WscGetSecurityProviderHealth(provider, ctypes.byref(health))
        state[name] = words.get(health.value, "unknown") if code == 0 else "unknown"
    return state


_LIST_APPS = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$shell = New-Object -ComObject WScript.Shell
$links = @{}
foreach ($place in 'CommonPrograms', 'Programs') {
  $folder = [Environment]::GetFolderPath($place)
  foreach ($file in Get-ChildItem -LiteralPath $folder -Recurse -Filter *.lnk) {
    $links[$file.BaseName] = $shell.CreateShortcut($file.FullName).TargetPath
  }
}
@{ apps = @(Get-StartApps | Select-Object Name, AppID); links = $links } |
  ConvertTo-Json -Compress -Depth 3
"""


def start_menu() -> Any:
    """Ask Windows for the apps in the Start menu, and where their shortcuts lead."""
    import json

    program = Path(os.environ["SYSTEMROOT"], "System32", "WindowsPowerShell", "v1.0")
    try:
        answer = subprocess.run(  # noqa: S603  # nosec B603
            [str(program / "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command",
             _LIST_APPS],
            capture_output=True,
            timeout=20,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        return json.loads(answer.stdout.decode("utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise PCControlError("Windows did not list the installed apps.") from exc


def exe_of(pid: int) -> str:
    """The program file of a process, or "" if Windows does not tell."""
    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return ""
