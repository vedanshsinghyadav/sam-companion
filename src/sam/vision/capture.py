"""Take one picture of the screen or a window. Only called by an action the user asked for.

There is no loop and no timer here, and nothing is written to disk. A window that protects
itself against pictures stays black.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from ctypes import wintypes
from dataclasses import dataclass, field

import psutil

from sam.pc_control import windows
from sam.pc_control.errors import PCControlError
from sam.vision.pictures import MAX_BYTES, Picture, from_clipboard_format, from_pixels

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("Vision works on Windows only.")

PAINT_S = 5.0
_HANGS = "The program of this window does not respond, so I can't take a picture of it."
_SYSTEM32 = 0x800
_user32 = ctypes.WinDLL("user32", winmode=_SYSTEM32, use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", winmode=_SYSTEM32, use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", winmode=_SYSTEM32, use_last_error=True)
_HANDLE = ctypes.c_void_p

_user32.GetDC.argtypes = (_HANDLE,)
_user32.GetDC.restype = _HANDLE
_user32.ReleaseDC.argtypes = (_HANDLE, _HANDLE)
_user32.PrintWindow.argtypes = (_HANDLE, _HANDLE, wintypes.UINT)
_user32.GetWindowRect.argtypes = (_HANDLE, ctypes.POINTER(wintypes.RECT))
_user32.IsIconic.argtypes = _user32.IsWindow.argtypes = (_HANDLE,)
_user32.IsHungAppWindow.argtypes = (_HANDLE,)
_user32.GetWindowTextW.argtypes = (_HANDLE, wintypes.LPWSTR, ctypes.c_int)
_user32.GetAncestor.argtypes = (_HANDLE, wintypes.UINT)
_user32.GetAncestor.restype = _HANDLE
_user32.GetClipboardData.argtypes = (wintypes.UINT,)
_user32.GetClipboardData.restype = _HANDLE
_user32.SetClipboardData.argtypes = (wintypes.UINT, _HANDLE)
_user32.SetClipboardData.restype = _HANDLE
_user32.OpenClipboard.argtypes = (_HANDLE,)
_user32.SetThreadDpiAwarenessContext.argtypes = (_HANDLE,)
_user32.SetThreadDpiAwarenessContext.restype = _HANDLE
_gdi32.CreateCompatibleDC.argtypes = (_HANDLE,)
_gdi32.CreateCompatibleDC.restype = _HANDLE
_gdi32.SelectObject.argtypes = (_HANDLE, _HANDLE)
_gdi32.SelectObject.restype = _HANDLE
_gdi32.DeleteObject.argtypes = _gdi32.DeleteDC.argtypes = (_HANDLE,)
_gdi32.CreateDIBSection.restype = _HANDLE
_gdi32.CreateDIBSection.argtypes = (
    _HANDLE, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), _HANDLE,
    wintypes.DWORD,
)  # fmt: skip
_gdi32.BitBlt.argtypes = (
    _HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, _HANDLE, ctypes.c_int,
    ctypes.c_int, wintypes.DWORD,
)  # fmt: skip
_kernel32.GetConsoleWindow.restype = _HANDLE
_kernel32.GlobalLock.argtypes = _kernel32.GlobalUnlock.argtypes = (_HANDLE,)
_kernel32.GlobalLock.restype = _HANDLE
_kernel32.GlobalSize.argtypes = _kernel32.GlobalFree.argtypes = (_HANDLE,)
_kernel32.GlobalSize.restype = ctypes.c_size_t
_kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
_kernel32.GlobalAlloc.restype = _HANDLE

_COPY = 0x00CC0020
_WHOLE_WINDOW = 2
_PICTURE, _TEXT = 8, 13  # Clipboard formats
_REAL_PIXELS = _HANDLE(-4)  # Without it, Windows gives small, blurred pictures.


@dataclass(frozen=True, slots=True)
class Window:
    handle: int
    pid: int
    title: str = field(repr=False)
    exe: str = ""

    @property
    def program(self) -> str:
        return os.path.basename(self.exe).removesuffix(".exe") or "an app"


@contextmanager
def _real_pixels() -> Iterator[None]:
    before = _user32.SetThreadDpiAwarenessContext(_REAL_PIXELS)
    try:
        yield
    finally:
        if before:
            _user32.SetThreadDpiAwarenessContext(_HANDLE(before))


def _title(handle: int) -> str:
    text = ctypes.create_unicode_buffer(300)
    _user32.GetWindowTextW(handle, text, 300)
    return "".join(c if c.isprintable() else " " for c in text.value).strip()


def _own() -> tuple[set[int], int]:
    """SAM's own processes and the terminal window she runs in."""
    mine = psutil.Process()
    pids = {mine.pid}
    with suppress(psutil.Error):
        for parent in mine.parents():
            if parent.name().casefold() == "explorer.exe":
                break  # It starts nearly everything, and also owns the folder windows.
            pids.add(parent.pid)
    console = _kernel32.GetConsoleWindow()
    owner = _user32.GetAncestor(console, 3) if console else None
    return pids, int(owner or console or 0)


def visible_windows() -> list[Window]:
    """The windows of other programs, the front one first. Minimized ones are left out."""
    pids, console = _own()
    return [
        Window(handle, pid, _title(handle), windows.exe_of(pid))
        for handle, pid in windows.app_windows()
        if pid not in pids and handle != console and not _user32.IsIconic(handle)
    ]


def _paint(width: int, height: int, window: int | None) -> Picture:
    if width < 1 or height < 1:
        raise PCControlError("The window has no size.")
    if width * height * 4 > MAX_BYTES * 2:
        raise PCControlError("The screen is too big for me. Please ask for one window.")

    class Info(ctypes.Structure):
        _fields_ = (
            ("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
            ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6),
        )  # fmt: skip

    info = Info(40, width, -height, 1, 32)
    screen = _user32.GetDC(None)
    memory = _gdi32.CreateCompatibleDC(screen)
    pixels = ctypes.c_void_p()
    bitmap = _gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(pixels), None, 0)
    before = _gdi32.SelectObject(memory, bitmap) if bitmap else None
    try:
        if not bitmap or not pixels.value:
            raise PCControlError("There is not enough memory for a picture.")
        if window is None:
            left, top = _user32.GetSystemMetrics(76), _user32.GetSystemMetrics(77)
            worked = _gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, _COPY)
        else:
            worked = _user32.PrintWindow(window, memory, _WHOLE_WINDOW)
        if not worked:
            raise PCControlError("Windows gave me no picture. The screen may be locked.")
        _gdi32.GdiFlush()
        return from_pixels(ctypes.string_at(pixels.value, width * height * 4), width, height)
    finally:
        if before:
            _gdi32.SelectObject(memory, before)
        if bitmap:
            _gdi32.DeleteObject(bitmap)
        _gdi32.DeleteDC(memory)
        _user32.ReleaseDC(None, screen)


def screen_picture() -> Picture:
    """All screens in one picture, taken once."""
    with _real_pixels():
        size = _user32.GetSystemMetrics(78), _user32.GetSystemMetrics(79)
        return _paint(*size, None)


def window_picture(handle: int) -> Picture:
    """One window alone, also where another one covers it."""
    # The program paints the window itself, so one that hangs would stop SAM too.
    if _user32.IsHungAppWindow(handle):
        raise PCControlError(_HANGS)
    box: list[Picture | PCControlError] = []

    def paint() -> None:
        try:
            box.append(_window_picture(handle))
        except PCControlError as exc:
            box.append(exc)

    thread = threading.Thread(target=paint, name="sam-window-picture", daemon=True)
    thread.start()
    thread.join(PAINT_S)
    if not box:
        raise PCControlError(_HANGS if thread.is_alive() else "Windows gave me no picture.")
    if isinstance(box[0], PCControlError):
        raise box[0]
    return box[0]


def _window_picture(handle: int) -> Picture:
    with _real_pixels():
        if not _user32.IsWindow(handle):
            raise PCControlError("The window is gone.")
        if _user32.IsIconic(handle):
            raise PCControlError("The window is minimized. Please open it first.")
        box = wintypes.RECT()
        if not _user32.GetWindowRect(handle, ctypes.byref(box)):
            raise PCControlError("The window is gone.")
        return _paint(box.right - box.left, box.bottom - box.top, handle)


@contextmanager
def _clipboard() -> Iterator[None]:
    if not _user32.OpenClipboard(None):
        raise PCControlError("Another program is using the clipboard. Please try again.")
    try:
        yield
    finally:
        _user32.CloseClipboard()


def copied_picture() -> Picture:
    """The picture that the user copied, for example with Windows + Shift + S."""
    with _clipboard():
        handle = _user32.GetClipboardData(_PICTURE)
        size = _kernel32.GlobalSize(handle) if handle else 0
        if not size:
            raise PCControlError(
                "There is no copied picture. Press Windows + Shift + S, mark a part of the "
                "screen, and ask again."
            )
        if size > MAX_BYTES:
            raise PCControlError("The copied picture is too big for me.")
        place = _kernel32.GlobalLock(handle)
        try:
            if not place:
                raise PCControlError("The copied picture is damaged.")
            data = ctypes.string_at(place, size)
        finally:
            _kernel32.GlobalUnlock(handle)
    return from_clipboard_format(data)


def copy_text(text: str) -> None:
    """Put text on the clipboard. Only for `--copy`, which the user types."""
    raw = text.replace("\0", "").replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le")
    raw += b"\0\0"
    with _clipboard():
        _user32.EmptyClipboard()
        handle = _kernel32.GlobalAlloc(0x0002, len(raw))
        place = _kernel32.GlobalLock(handle) if handle else None
        if not place:
            raise PCControlError("There is not enough memory to copy the text.")
        ctypes.memmove(place, raw, len(raw))
        _kernel32.GlobalUnlock(handle)
        if not _user32.SetClipboardData(_TEXT, handle):  # Else Windows owns the memory.
            _kernel32.GlobalFree(handle)
            raise PCControlError("Windows did not take the text.")
