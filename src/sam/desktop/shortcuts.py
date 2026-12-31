"""Shortcuts of Windows (`.lnk`), made with the interface of Windows itself."""

from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any

from sam.core.errors import SamError
from sam.desktop.native import APP_ID

_FOLDERS = {
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "start_menu": "A77F5D77-2E2B-44C3-A6A2-ABA601054A51",
    "startup": "B97D20BB-F46A-4C97-BA10-5E3608430854",
}
_LINK = "00021401-0000-0000-C000-000000000046"
_SHELL_LINK = "000214F9-0000-0000-C000-000000000046"
_FILE = "0000010B-0000-0000-C000-000000000046"
_STORE = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"
_APP_ID_KEY = ("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3", 5)
_P = ctypes.c_void_p
_TEXT = wintypes.LPCWSTR


class ShortcutError(SamError):
    """A shortcut could not be made or removed."""


class _Key(ctypes.Structure):
    _fields_ = [("group", ctypes.c_byte * 16), ("number", wintypes.DWORD)]


class _Text(ctypes.Structure):
    _fields_ = [("kind", wintypes.USHORT), ("a", wintypes.WORD * 3), ("text", _TEXT), ("b", _P)]


def _guid(text: str) -> Any:
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(thing: Any, place: int, kinds: tuple[Any, ...] = (), *arguments: Any) -> int:
    """Call the function at this place of an interface."""
    table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(_P))[0], ctypes.POINTER(_P))
    function = ctypes.WINFUNCTYPE(ctypes.c_long, _P, *kinds)(table[place])
    return int(function(thing, *arguments))


def _must(result: int) -> None:
    if result < 0:
        raise ShortcutError(f"Windows refused the shortcut (0x{result & 0xFFFFFFFF:08X}).")


def known_folder(name: str) -> Path:
    """The real place of the user's desktop or Start menu, also if it was moved to OneDrive."""
    if sys.platform != "win32":
        raise ShortcutError("Shortcuts need Windows.")
    shell = ctypes.WinDLL("shell32.dll", winmode=0x800)
    find = shell.SHGetKnownFolderPath
    find.restype, find.argtypes = ctypes.c_long, (_P, wintypes.DWORD, _P, ctypes.POINTER(_P))
    found = _P()
    try:
        _must(find(ctypes.byref(_guid(_FOLDERS[name])), 0, None, ctypes.byref(found)))
        return Path(ctypes.wstring_at(found.value or 0))
    finally:
        ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
        ole.CoTaskMemFree.argtypes = (_P,)
        ole.CoTaskMemFree(found)


def make_shortcut(
    place: Path, program: Path, arguments: str, folder: Path, icon: Path, about: str
) -> None:
    """Write one shortcut. An older one with this name is replaced."""
    if sys.platform != "win32":
        raise ShortcutError("Shortcuts need Windows.")
    ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
    ole.CoCreateInstance.argtypes = (_P, _P, wintypes.DWORD, _P, ctypes.POINTER(_P))
    ole.CoCreateInstance.restype = ctypes.c_long
    started = ole.CoInitializeEx(None, 2) in (0, 1)
    link, store, file = _P(), _P(), _P()
    text, number = (_TEXT,), ctypes.c_int
    try:
        kind, wanted = _guid(_LINK), _guid(_SHELL_LINK)
        _must(ole.CoCreateInstance(
            ctypes.byref(kind), None, 1, ctypes.byref(wanted), ctypes.byref(link)
        ))  # fmt: skip
        _must(_call(link, 20, text, str(program)))
        _must(_call(link, 11, text, arguments))
        _must(_call(link, 9, text, str(folder)))
        _must(_call(link, 7, text, about))
        _must(_call(link, 17, (_TEXT, number), str(icon), 0))
        kinds = (_P, ctypes.POINTER(_P))
        _must(_call(link, 0, kinds, ctypes.byref(_guid(_STORE)), ctypes.byref(store)))
        key = _Key(_guid(_APP_ID_KEY[0]), _APP_ID_KEY[1])
        value = _Text(kind=31, text=APP_ID)
        _must(_call(store, 6, (_P, _P), ctypes.byref(key), ctypes.byref(value)))
        _must(_call(store, 7))
        _must(_call(link, 0, kinds, ctypes.byref(_guid(_FILE)), ctypes.byref(file)))
        place.parent.mkdir(parents=True, exist_ok=True)
        _must(_call(file, 6, (_TEXT, wintypes.BOOL), str(place), True))
    finally:
        for thing in (file, store, link):
            if thing:
                _call(thing, 2)
        if started:
            ole.CoUninitialize()
