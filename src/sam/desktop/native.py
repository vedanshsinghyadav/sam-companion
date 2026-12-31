"""What Tk cannot do on Windows: one window only, a dark title bar, and the icon by the clock."""

from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

from sam.desktop.launcher import signal_name

APP_ID = "SAM.Samriddhi.Companion"  # Joins the window with its shortcut on the task bar.
_LRESULT = ctypes.c_ssize_t
_ALREADY_EXISTS = 183
_WM_TRAY, _WM_SHOW, _WM_CLOSE = 0x8001, 0x8002, 0x0010
_LEFT_UP, _LEFT_DOUBLE, _RIGHT_UP = 0x0202, 0x0203, 0x0205
_MOD_FLAGS = 0x1 | 0x2 | 0x4  # NIF_MESSAGE, NIF_ICON, NIF_TIP
_WndProc = ctypes.WINFUNCTYPE(
    _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
) if sys.platform == "win32" else None  # fmt: skip


class _WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("procedure", ctypes.c_void_p), ("a", ctypes.c_int),
        ("b", ctypes.c_int), ("instance", ctypes.c_void_p), ("icon", ctypes.c_void_p),
        ("cursor", ctypes.c_void_p), ("brush", ctypes.c_void_p), ("menu", wintypes.LPCWSTR),
        ("name", wintypes.LPCWSTR),
    ]  # fmt: skip


class _IconData(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("window", wintypes.HWND), ("number", wintypes.UINT),
        ("flags", wintypes.UINT), ("message", wintypes.UINT), ("icon", ctypes.c_void_p),
        ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD), ("mask", wintypes.DWORD),
        ("info", wintypes.WCHAR * 256), ("version", wintypes.UINT),
        ("title", wintypes.WCHAR * 64), ("info_flags", wintypes.DWORD),
        ("guid", ctypes.c_byte * 16), ("balloon", ctypes.c_void_p),
    ]  # fmt: skip


def _library(name: str, **functions: tuple[Any, tuple[Any, ...]]) -> Any:
    library = ctypes.WinDLL(name, use_last_error=True, winmode=0x800)  # From Windows only.
    for function, (result, arguments) in functions.items():
        found = getattr(library, function)
        found.restype, found.argtypes = result, arguments
    return library


_P = ctypes.c_void_p


def _kernel() -> Any:
    return _library(
        "kernel32.dll",
        CreateEventW=(_P, (_P, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)),
        SetEvent=(wintypes.BOOL, (_P,)), CloseHandle=(wintypes.BOOL, (_P,)),
        WaitForSingleObject=(wintypes.DWORD, (_P, wintypes.DWORD)),
        GetModuleHandleW=(_P, (wintypes.LPCWSTR,)),
    )  # fmt: skip


def _user() -> Any:
    h, u, i = wintypes.HWND, wintypes.UINT, ctypes.c_int
    return _library(
        "user32.dll",
        AllowSetForegroundWindow=(wintypes.BOOL, (wintypes.DWORD,)),
        MessageBoxW=(i, (h, wintypes.LPCWSTR, wintypes.LPCWSTR, u)),
        SetProcessDpiAwarenessContext=(wintypes.BOOL, (_P,)),
        GetAncestor=(h, (h, u)),
        RegisterClassW=(wintypes.ATOM, (_P,)),
        UnregisterClassW=(wintypes.BOOL, (wintypes.LPCWSTR, _P)),
        CreateWindowExW=(h, (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                             i, i, i, i, _P, _P, _P, _P)),
        DefWindowProcW=(_LRESULT, (h, u, wintypes.WPARAM, wintypes.LPARAM)),
        DestroyWindow=(wintypes.BOOL, (h,)), PostQuitMessage=(None, (i,)),
        PostMessageW=(wintypes.BOOL, (h, u, wintypes.WPARAM, wintypes.LPARAM)),
        GetMessageW=(i, (_P, h, u, u)), DispatchMessageW=(_LRESULT, (_P,)),
        RegisterWindowMessageW=(u, (wintypes.LPCWSTR,)),
        LoadImageW=(_P, (_P, wintypes.LPCWSTR, u, i, i, u)), DestroyIcon=(wintypes.BOOL, (_P,)),
        LoadIconW=(_P, (_P, _P)), GetSystemMetrics=(i, (i,)),
        SetForegroundWindow=(wintypes.BOOL, (h,)), GetCursorPos=(wintypes.BOOL, (_P,)),
        CreatePopupMenu=(_P, ()), AppendMenuW=(wintypes.BOOL, (_P, u, _P, wintypes.LPCWSTR)),
        TrackPopupMenu=(i, (_P, u, i, i, i, h, _P)), DestroyMenu=(wintypes.BOOL, (_P,)),
    )  # fmt: skip


class OneWindow:
    """Lets a second start show the first window instead of opening another one."""

    def __init__(self, root: Path) -> None:
        self._kernel = _kernel()
        self._event = self._kernel.CreateEventW(None, False, False, signal_name(root))
        self.is_first = ctypes.get_last_error() != _ALREADY_EXISTS

    def call_first(self) -> None:
        """Ask the window that is already open to come to the front."""
        _user().AllowSetForegroundWindow(0xFFFFFFFF)
        self._kernel.SetEvent(self._event)

    def was_called(self) -> bool:
        return bool(self._event) and self._kernel.WaitForSingleObject(self._event, 0) == 0

    def close(self) -> None:
        event, self._event = self._event, None
        if event:
            self._kernel.CloseHandle(event)


def be_sharp() -> None:
    """Draw at the real resolution of the screen. Must run before the first window."""
    _user().SetProcessDpiAwarenessContext(_P(-4 & (2 ** (8 * ctypes.sizeof(_P)) - 1)))
    shell = _library("shell32.dll", SetCurrentProcessExplicitAppUserModelID=(
        ctypes.c_long, (wintypes.LPCWSTR,)))  # fmt: skip
    shell.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def dark_title(window_id: int, dark: bool, color: str) -> None:
    """Give the title bar the colors of the window (Windows 11; older ones ignore it)."""
    handle = _user().GetAncestor(window_id, 2)
    dwm = _library("dwmapi.dll", DwmSetWindowAttribute=(
        ctypes.c_long, (wintypes.HWND, wintypes.DWORD, _P, wintypes.DWORD)))  # fmt: skip
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    for attribute, value in ((20, int(dark)), (35, red | green << 8 | blue << 16)):
        data = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(handle, attribute, ctypes.byref(data), 4)


def say(title: str, text: str) -> None:
    """A message box of Windows, for faults before there is a window."""
    if sys.platform == "win32":
        _user().MessageBoxW(None, text, title, 0x10 | 0x10000)


class TrayIcon:
    """SAM's icon next to the clock. `on_choice` gets `show` or a menu key, in its own thread."""

    def __init__(
        self, icon: Path, live_icon: Path, menu: Callable[[], list[tuple[str, str]]],
        on_choice: Callable[[str], None],
    ) -> None:  # fmt: skip
        self._icon_paths, self._menu, self._on_choice = (icon, live_icon), menu, on_choice
        self._now = ("SAM", False)
        self._window: int | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sam-tray", daemon=True)
        self._thread.start()
        self._ready.wait(5)

    @property
    def is_shown(self) -> bool:
        return self._window is not None

    def show(self, text: str, live: bool) -> None:
        """Say what SAM does. `live` adds the yellow dot: she hears or sees something."""
        if (text, live) != self._now:
            self._now = (text, live)
            if (window := self._window) is not None:
                self._user.PostMessageW(window, _WM_SHOW, 0, 0)

    def close(self) -> None:
        if self._window is not None:
            self._user.PostMessageW(self._window, _WM_CLOSE, 0, 0)
        self._thread.join(5)

    def _run(self) -> None:
        user = self._user = _user()
        shell = _library("shell32.dll", Shell_NotifyIconW=(wintypes.BOOL, (wintypes.DWORD, _P)))
        module = _kernel().GetModuleHandleW(None)
        name = f"SamTray{id(self):x}"
        explorer_back = user.RegisterWindowMessageW("TaskbarCreated")
        size = user.GetSystemMetrics(49)
        pictures = [user.LoadImageW(None, str(p), 1, size, size, 0x10) for p in self._icon_paths]
        data = _IconData(size=ctypes.sizeof(_IconData), number=1, flags=_MOD_FLAGS,
                         message=_WM_TRAY)  # fmt: skip

        def fill() -> None:
            text, live = self._now
            data.tip = text[:127]
            data.icon = pictures[live] or user.LoadIconW(None, 32515 if live else 32512)

        fill()

        def handle(window: int, message: int, first: int, second: int) -> int:
            if message == _WM_TRAY:
                if second in (_LEFT_UP, _LEFT_DOUBLE):
                    self._on_choice("show")
                elif second == _RIGHT_UP:
                    self._open_menu(window)
                return 0
            if message == _WM_SHOW:
                fill()
                shell.Shell_NotifyIconW(1, ctypes.byref(data))
                return 0
            if message == explorer_back:  # The task bar was started anew.
                shell.Shell_NotifyIconW(0, ctypes.byref(data))
                return 0
            if message == _WM_CLOSE:
                user.DestroyWindow(window)
                user.PostQuitMessage(0)
                return 0
            return int(user.DefWindowProcW(window, message, first, second))

        assert _WndProc is not None  # noqa: S101  # nosec B101  # Only for the type checker.
        procedure = _WndProc(handle)
        window_class = _WindowClass(
            procedure=ctypes.cast(procedure, _P), instance=module, name=name
        )
        try:
            if not user.RegisterClassW(ctypes.byref(window_class)):
                return
            window = user.CreateWindowExW(0, name, "SAM", 0, 0, 0, 0, 0, None, None, module, None)
            data.window = window
            if not window or not shell.Shell_NotifyIconW(0, ctypes.byref(data)):
                return
            self._window = window
            self._ready.set()
            message = wintypes.MSG()
            while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user.DispatchMessageW(ctypes.byref(message))
        finally:
            self._window = None
            if data.window:
                shell.Shell_NotifyIconW(2, ctypes.byref(data))
            user.UnregisterClassW(name, module)
            for picture in filter(None, pictures):
                user.DestroyIcon(picture)
            self._ready.set()

    def _open_menu(self, window: int) -> None:
        user, items = self._user, self._menu()
        menu = user.CreatePopupMenu()
        try:
            for number, (_, text) in enumerate(items, 1):
                user.AppendMenuW(menu, 0, _P(number), text)
            place = wintypes.POINT()
            user.GetCursorPos(ctypes.byref(place))
            user.SetForegroundWindow(window)  # Or the menu would stay open.
            chosen = user.TrackPopupMenu(menu, 0x0100, place.x, place.y, 0, window, None)
        finally:
            user.DestroyMenu(menu)
        if chosen:
            self._on_choice(items[chosen - 1][0])
