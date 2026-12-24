"""The avatar's own small window: see-through, movable, and drawn only when needed.

It lives on one thread that sleeps between pictures. It takes no keyboard focus, reads
nothing from the screen, and clicks beside the figure reach the programs behind it.
"""

from __future__ import annotations

import ctypes
import logging
import math
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass, replace
from typing import Any

from sam.avatar.animator import Animator
from sam.avatar.character import Character
from sam.avatar.errors import AvatarError
from sam.avatar.gdiplus import Painter

logger = logging.getLogger("sam.avatar")

MIN_HEIGHT, MAX_HEIGHT = 120, 1000  # At a Windows scale of 100%.
_STEP = 1.1  # One turn of the mouse wheel.
_START_S = 10.0
_MARGIN = 16

# Windows messages and flags
_WM_DESTROY, _WM_SIZE, _WM_CLOSE, _WM_DISPLAYCHANGE = 0x0002, 0x0005, 0x0010, 0x007E
_WM_MOUSEACTIVATE, _WM_NCHITTEST, _WM_NCLBUTTONDBLCLK = 0x0021, 0x0084, 0x00A3
_WM_NCRBUTTONUP, _WM_TIMER, _WM_MOUSEWHEEL = 0x00A5, 0x0113, 0x020A
_WM_ENTERMENULOOP, _WM_EXITMENULOOP = 0x0211, 0x0212
_WM_ENTERSIZEMOVE, _WM_EXITSIZEMOVE, _WM_DPICHANGED = 0x0231, 0x0232, 0x02E0
_WM_WAKE, _WM_TOGGLE = 0x8001, 0x8002  # Our own.
_HTCAPTION, _MA_NOACTIVATE, _SIZE_MINIMIZED = 2, 3, 1
_WS_POPUP, _WS_SYSMENU, _WS_MINIMIZEBOX = 0x80000000, 0x00080000, 0x00020000
_EX_TOPMOST, _EX_CLICK_THROUGH, _EX_APPWINDOW, _EX_LAYERED = 0x8, 0x20, 0x40000, 0x80000
_SW_SHOWNOACTIVATE, _SW_MINIMIZE = 4, 6
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE = 0x1, 0x2, 0x10
_TOPMOST, _NOT_TOPMOST = -1, -2
_PER_MONITOR_V2 = -4
_MENU_MINIMIZE, _MENU_TOP, _MENU_LARGER, _MENU_SMALLER, _MENU_CLOSE = range(1, 6)

_LRESULT = ctypes.c_ssize_t
_WndProc = (
    ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    if sys.platform == "win32"
    else ctypes.CFUNCTYPE(_LRESULT)
)


class _WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("procedure", _WndProc),
        ("class_extra", ctypes.c_int),
        ("window_extra", ctypes.c_int),
        ("instance", wintypes.HINSTANCE),
        ("icon", wintypes.HANDLE),
        ("cursor", wintypes.HANDLE),
        ("background", wintypes.HANDLE),
        ("menu", wintypes.LPCWSTR),
        ("name", wintypes.LPCWSTR),
    ]


class _Blend(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ubyte) for name in ("operation", "flags", "opacity", "format")]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("screen", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


@dataclass(frozen=True, slots=True)
class Placement:
    """Where the window is and how it behaves. The user can change this with the mouse."""

    height: int = 360  # At a Windows scale of 100%.
    position: tuple[int, int] | None = None  # Top left, in pixels. None: bottom right.
    always_on_top: bool = True
    click_through: bool = False


def fitted(
    left: int, top: int, width: int, height: int, area: tuple[int, int, int, int]
) -> tuple[int, int]:
    """Return the nearest position at which the window lies inside `area`."""
    x = max(area[0], min(left, area[2] - width))
    return x, max(area[1], min(top, area[3] - height))


def _load_user32() -> Any:
    if sys.platform != "win32":
        raise AvatarError("The avatar needs Windows.")
    user = ctypes.WinDLL("user32.dll", use_last_error=True, winmode=0x800)  # From Windows only.
    h, i, u, p = wintypes.HWND, ctypes.c_int, wintypes.UINT, ctypes.c_void_p
    signatures: dict[str, tuple[Any, tuple[Any, ...]]] = {
        "RegisterClassW": (wintypes.ATOM, (p,)),
        "UnregisterClassW": (wintypes.BOOL, (wintypes.LPCWSTR, p)),
        "CreateWindowExW": (h, (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.DWORD, i, i, i, i, p, p, p, p)),
        "DestroyWindow": (wintypes.BOOL, (h,)),
        "DefWindowProcW": (_LRESULT, (h, u, wintypes.WPARAM, wintypes.LPARAM)),
        "ShowWindow": (wintypes.BOOL, (h, i)),
        "IsIconic": (wintypes.BOOL, (h,)),
        "GetWindowRect": (wintypes.BOOL, (h, p)),
        "GetDpiForWindow": (u, (h,)),
        "SetWindowPos": (wintypes.BOOL, (h, p, i, i, i, i, u)),
        "SetThreadDpiAwarenessContext": (p, (p,)),
        "UpdateLayeredWindow": (wintypes.BOOL, (h, p, p, p, p, p, wintypes.DWORD, p,
                                                wintypes.DWORD)),
        "MonitorFromRect": (p, (p, wintypes.DWORD)),
        "GetMonitorInfoW": (wintypes.BOOL, (p, p)),
        "SystemParametersInfoW": (wintypes.BOOL, (u, u, p, u)),
        "PostMessageW": (wintypes.BOOL, (h, u, wintypes.WPARAM, wintypes.LPARAM)),
        "PeekMessageW": (wintypes.BOOL, (p, h, u, u, u)),
        "TranslateMessage": (wintypes.BOOL, (p,)),
        "DispatchMessageW": (_LRESULT, (p,)),
        "MsgWaitForMultipleObjectsEx": (wintypes.DWORD, (wintypes.DWORD, p, wintypes.DWORD,
                                                         wintypes.DWORD, wintypes.DWORD)),
        "SetTimer": (p, (h, p, u, p)),
        "KillTimer": (wintypes.BOOL, (h, p)),
        "LoadCursorW": (p, (p, p)),
        "GetCursorPos": (wintypes.BOOL, (p,)),
        "SetForegroundWindow": (wintypes.BOOL, (h,)),
        "CreatePopupMenu": (p, ()),
        "AppendMenuW": (wintypes.BOOL, (p, u, p, wintypes.LPCWSTR)),
        "TrackPopupMenu": (i, (p, u, i, i, i, h, p)),
        "DestroyMenu": (wintypes.BOOL, (p,)),
    }  # fmt: skip
    for name, (result, arguments) in signatures.items():
        function = getattr(user, name)
        function.restype, function.argtypes = result, arguments
    return user


class AvatarWindow:
    """Open it with `open()`, end it with `close()`. Both may be called from any thread."""

    def __init__(
        self,
        character: Character,
        animator: Animator,
        placement: Placement,
        *,
        hidden: bool = False,
    ) -> None:
        self._character = character
        self._animator = animator
        self._hidden = hidden  # For tests: everything works, but nothing is seen.
        self.placement = placement
        self.pictures = 0  # Drawn so far.
        self.error: str | None = None
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._handle: int | None = None
        self._painter: Painter | None = None
        self._minimized = False
        self._gone = False
        self._due = 0.0
        self._user: Any = None

    # From any thread

    @property
    def is_open(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._handle is not None

    def open(self) -> None:
        """Show the window, or raise AvatarError."""
        if self._thread is not None:
            raise AvatarError("This avatar window was opened before.")
        self._thread = threading.Thread(target=self._run, name="sam-avatar", daemon=True)
        self._thread.start()
        if not self._ready.wait(_START_S):
            self.close()
            raise AvatarError("The avatar window did not open in time.")
        if self.error is not None:
            self._thread.join()
            raise AvatarError(self.error)

    def close(self) -> None:
        """Close the window and wait until it is gone."""
        self._post(_WM_CLOSE)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(_START_S)

    def wake(self) -> None:
        """Say that something changed, so that the next picture does not wait."""
        self._post(_WM_WAKE)

    def toggle(self) -> None:
        """Minimize the window, or bring it back."""
        self._post(_WM_TOGGLE)

    def _post(self, message: int) -> None:
        if (handle := self._handle) is not None:
            self._user.PostMessageW(handle, message, 0, 0)

    # On the window thread

    def _run(self) -> None:
        opened = False
        try:
            self._user = _load_user32()
            # Sharp at every Windows scale. This counts for this thread only.
            self._user.SetThreadDpiAwarenessContext(_PER_MONITOR_V2)
            self._live()
            opened = True
        except AvatarError as exc:
            self.error = str(exc)
        except Exception as exc:  # A fault here must never reach the conversation.
            self.error = f"The avatar stopped ({type(exc).__name__})."
        finally:
            self._handle = None
            self._free_painter()
            if self.error is not None:
                logger.warning("%s", self.error)
            if not opened:
                self._ready.set()

    def _live(self) -> None:
        user = self._user
        name = f"SamAvatar{id(self):x}"
        procedure = _WndProc(self._handle_message)
        instance = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetModuleHandleW
        instance.restype, instance.argtypes = ctypes.c_void_p, (ctypes.c_void_p,)
        module = instance(None)
        arrow = user.LoadCursorW(None, 32512)
        window_class = _WindowClass(
            0, procedure, 0, 0, module, None, arrow, None, None, name
        )
        if not user.RegisterClassW(ctypes.byref(window_class)):
            raise AvatarError("The avatar window could not be prepared.")
        try:
            extra = _EX_LAYERED | _EX_APPWINDOW
            extra |= _EX_TOPMOST if self.placement.always_on_top else 0
            extra |= _EX_CLICK_THROUGH if self.placement.click_through else 0
            x, y = self.placement.position or (0, 0)
            handle = user.CreateWindowExW(
                extra, name, "SAM", _WS_POPUP | _WS_SYSMENU | _WS_MINIMIZEBOX,
                x, y, 1, 1, None, None, module, None,
            )  # fmt: skip
            if not handle:
                raise AvatarError("The avatar window could not be opened.")
            self._handle = handle
            try:
                self._resize(self.placement.height, place=True)
                self._draw()
                if not self._hidden:
                    user.ShowWindow(handle, _SW_SHOWNOACTIVATE)
                self._ready.set()
                self._loop()
            finally:
                if not self._gone:
                    user.DestroyWindow(handle)
        finally:
            user.UnregisterClassW(name, module)

    def _loop(self) -> None:
        message = wintypes.MSG()
        while not self._gone and self.error is None:
            wait_s = None if self._minimized else self._due - time.monotonic()
            if wait_s is not None and wait_s <= 0:
                self._draw()
                wait_s = self._due - time.monotonic()
            # Rounded up, or it would wake up just before the picture is due.
            wait_ms = 0xFFFFFFFF if wait_s is None else max(0, math.ceil(min(wait_s, 60) * 1000))
            # QS_ALLINPUT, and also for messages that have been seen before.
            self._user.MsgWaitForMultipleObjectsEx(0, None, wait_ms, 0x04FF, 0x4)
            while not self._gone and self._user.PeekMessageW(
                ctypes.byref(message), None, 0, 0, 1
            ):
                self._user.TranslateMessage(ctypes.byref(message))
                self._user.DispatchMessageW(ctypes.byref(message))

    def _draw(self) -> None:
        if self._painter is None or self._handle is None:
            return
        started = time.monotonic()
        self._painter.draw(self._animator.pose())
        size = wintypes.SIZE(self._painter.width, self._painter.height)
        blend = _Blend(0, 0, 255, 1)  # Uses the opacity of every pixel.
        shown = self._user.UpdateLayeredWindow(
            self._handle, None, None, ctypes.byref(size), self._painter.dc,
            ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2,
        )  # fmt: skip
        if shown:
            self.pictures += 1
        wait = self._animator.next_picture_in()
        self._due = started + (60.0 if wait is None else max(wait, 0.01))

    def _free_painter(self) -> None:
        if self._painter is not None:
            self._painter.close()
            self._painter = None

    def _rect(self) -> wintypes.RECT:
        rect = wintypes.RECT()
        self._user.GetWindowRect(self._handle, ctypes.byref(rect))
        return rect

    def _work_area(self, rect: wintypes.RECT | None) -> tuple[int, int, int, int]:
        """The part of the nearest screen without the task bar."""
        area = wintypes.RECT()
        if rect is None:  # The main screen.
            self._user.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
        else:
            info = _MonitorInfo(ctypes.sizeof(_MonitorInfo))
            monitor = self._user.MonitorFromRect(ctypes.byref(rect), 2)
            self._user.GetMonitorInfoW(monitor, ctypes.byref(info))
            area = info.work
        return area.left, area.top, area.right, area.bottom

    def _resize(self, height: int, *, place: bool = False) -> None:
        """Change the height and keep the shape. The feet stay where they are."""
        if self._handle is None:
            return
        height = max(MIN_HEIGHT, min(MAX_HEIGHT, height))
        saved = self.placement.position
        before = self._rect()
        area = self._work_area(before if saved or not place else None)
        scale = (self._user.GetDpiForWindow(self._handle) or 96) / 96
        pixels = max(1, min(round(height * scale), area[3] - area[1]))
        if self._painter is None or self._painter.height != pixels:
            painter = Painter(self._character, pixels)  # First, so that a failure loses nothing.
            self._free_painter()
            self._painter = painter
        width = self._painter.width
        if place and saved is None:
            left, top = area[2] - width - _MARGIN, area[3] - pixels
        elif place:
            left, top = before.left, before.top
        else:
            left, top = (before.left + before.right - width) // 2, before.bottom - pixels
        left, top = fitted(left, top, width, pixels, area)
        self._user.SetWindowPos(
            self._handle, None, left, top, width, pixels, 0x4 | _SWP_NOACTIVATE
        )
        self.placement = replace(
            self.placement, height=height, position=None if place and not saved else (left, top)
        )
        self._due = 0.0

    def _moved(self) -> None:
        rect = self._rect()
        width, height = rect.right - rect.left, rect.bottom - rect.top
        left, top = fitted(rect.left, rect.top, width, height, self._work_area(rect))
        if (left, top) != (rect.left, rect.top):  # Never lost beside the screen.
            self._user.SetWindowPos(
                self._handle, None, left, top, 0, 0, 0x4 | _SWP_NOSIZE | _SWP_NOACTIVATE
            )
        self.placement = replace(self.placement, position=(left, top))

    def _keep_on_top(self, on: bool) -> None:
        self.placement = replace(self.placement, always_on_top=on)
        self._user.SetWindowPos(
            self._handle, _TOPMOST if on else _NOT_TOPMOST, 0, 0, 0, 0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
        )  # fmt: skip

    def _menu(self) -> None:
        """The menu of the right mouse button."""
        user = self._user
        menu = user.CreatePopupMenu()
        try:
            top = 0x8 if self.placement.always_on_top else 0
            for flags, item, text in (
                (0, _MENU_MINIMIZE, "Minimize"),
                (top, _MENU_TOP, "Always on top"),
                (0, _MENU_LARGER, "Larger"),
                (0, _MENU_SMALLER, "Smaller"),
                (0x800, 0, None),
                (0, _MENU_CLOSE, "Close the avatar"),
            ):
                user.AppendMenuW(menu, flags, item, text)
            point = wintypes.POINT()
            user.GetCursorPos(ctypes.byref(point))
            user.SetForegroundWindow(self._handle)  # Or the menu would not close by itself.
            chosen = user.TrackPopupMenu(menu, 0x100, point.x, point.y, 0, self._handle, None)
        finally:
            user.DestroyMenu(menu)
        self._choose(chosen)

    def _choose(self, item: int) -> None:
        if item == _MENU_MINIMIZE:
            self._user.ShowWindow(self._handle, _SW_MINIMIZE)
        elif item == _MENU_TOP:
            self._keep_on_top(not self.placement.always_on_top)
        elif item in (_MENU_LARGER, _MENU_SMALLER):
            factor = _STEP**2 if item == _MENU_LARGER else _STEP**-2
            self._resize(round(self.placement.height * factor))
        elif item == _MENU_CLOSE:
            self._user.PostMessageW(self._handle, _WM_CLOSE, 0, 0)

    def _handle_message(self, handle: int, message: int, first: int, second: int) -> int:
        try:
            result = self._react(message, first, second)
        except Exception as exc:  # Python would only print it; end the window instead.
            self.error = f"The avatar stopped ({type(exc).__name__})."
            result = 0
        if result is not None:
            return result
        return int(self._user.DefWindowProcW(handle, message, first, second))

    def _react(self, message: int, first: int, second: int) -> int | None:
        """Handle one message. None leaves it to Windows."""
        if message == _WM_DESTROY:
            self._gone = True
            self._handle = None
            return 0
        if self._handle is None:  # Still being created.
            return None
        if message == _WM_NCHITTEST:
            return _HTCAPTION  # The whole figure can be dragged.
        if message == _WM_MOUSEACTIVATE:
            return _MA_NOACTIVATE  # A click must not take the keyboard from another program.
        if message == _WM_NCLBUTTONDBLCLK:
            return 0  # Windows would maximize it.
        if message == _WM_NCRBUTTONUP:
            self._menu()
            return 0
        if message == _WM_MOUSEWHEEL:
            turned = ctypes.c_short(first >> 16 & 0xFFFF).value / 120
            self._resize(round(self.placement.height * _STEP ** max(-5, min(5, turned))))
            return 0
        if message == _WM_SIZE:
            self._minimized = first == _SIZE_MINIMIZED
            self._due = 0.0
            return None
        if message == _WM_TOGGLE:
            show = _SW_SHOWNOACTIVATE if self._user.IsIconic(self._handle) else _SW_MINIMIZE
            if not self._hidden:
                self._user.ShowWindow(self._handle, show)
            return 0
        if message in (_WM_ENTERSIZEMOVE, _WM_ENTERMENULOOP):
            # Windows runs its own loop now, so a timer keeps the figure alive.
            self._user.SetTimer(self._handle, 1, 40, None)
        elif message in (_WM_EXITSIZEMOVE, _WM_EXITMENULOOP):
            self._user.KillTimer(self._handle, 1)
            if message == _WM_EXITSIZEMOVE:
                self._moved()
        elif message == _WM_TIMER and not self._minimized:
            self._draw()
        elif message in (_WM_DPICHANGED, _WM_DISPLAYCHANGE):
            self._resize(self.placement.height)
        elif message == _WM_WAKE:
            self._due = 0.0
        elif message == _WM_CLOSE:
            self._user.DestroyWindow(self._handle)
        else:
            return None
        return 0
