"""A small drawing surface on GDI+, which is part of Windows. Uses the processor only."""

from __future__ import annotations

import ctypes
import math
import sys
from ctypes import wintypes
from typing import Any

from sam.avatar.character import Character, Colour, Gradient, Group, Shape
from sam.avatar.errors import AvatarError
from sam.avatar.pose import Pose

_PREMULTIPLIED_ARGB = 0xE200B
_ANTIALIAS, _HALF_PIXEL = 4, 4
_WORLD_UNIT, _ROUND = 0, 2
_TILE_FLIP_XY = 3
_REPLACE = 0
_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

Matrix = tuple[float, float, float, float, float, float]


class _Startup(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("callback", ctypes.c_void_p),
        ("no_thread", wintypes.BOOL),
        ("no_codecs", wintypes.BOOL),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("rest", wintypes.DWORD * 6),
    ]


class _PointF(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float)]


_P, _F, _I, _U = ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_uint32
_SIGNATURES: dict[str, tuple[Any, ...]] = {
    "GdipCreateBitmapFromScan0": (_I, _I, _I, _I, _P, _P),
    "GdipGetImageGraphicsContext": (_P, _P),
    "GdipDisposeImage": (_P,),
    "GdipDeleteGraphics": (_P,),
    "GdipSetSmoothingMode": (_P, _I),
    "GdipSetPixelOffsetMode": (_P, _I),
    "GdipGraphicsClear": (_P, _U),
    "GdipFlush": (_P, _I),
    "GdipCreateMatrix": (_P,),
    "GdipSetMatrixElements": (_P, _F, _F, _F, _F, _F, _F),
    "GdipDeleteMatrix": (_P,),
    "GdipSetWorldTransform": (_P, _P),
    "GdipCreatePath2": (_P, _P, _I, _I, _P),
    "GdipDeletePath": (_P,),
    "GdipSetClipPath": (_P, _P, _I),
    "GdipResetClip": (_P,),
    "GdipCreateSolidFill": (_U, _P),
    "GdipCreateLineBrush": (_P, _P, _U, _U, _I, _P),
    "GdipDeleteBrush": (_P,),
    "GdipCreatePen1": (_U, _F, _I, _P),
    "GdipSetPenLineJoin": (_P, _I),
    "GdipSetPenLineCap197819": (_P, _I, _I, _I),
    "GdipDeletePen": (_P,),
    "GdipFillPath": (_P, _P, _P),
    "GdipDrawPath": (_P, _P, _P),
}


class _Library:
    """GDI+ and GDI, loaded from the Windows folder on first use."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise AvatarError("The avatar needs Windows.")
        system = 0x800  # LOAD_LIBRARY_SEARCH_SYSTEM32: never a file from another folder.
        self._plus = ctypes.WinDLL("gdiplus.dll", winmode=system)
        self.gdi = ctypes.WinDLL("gdi32.dll", winmode=system)
        self.gdi.CreateCompatibleDC.restype = _P
        self.gdi.CreateCompatibleDC.argtypes = (_P,)
        self.gdi.CreateDIBSection.restype = _P
        self.gdi.CreateDIBSection.argtypes = (_P, _P, wintypes.UINT, _P, _P, wintypes.DWORD)
        self.gdi.SelectObject.restype = _P
        self.gdi.SelectObject.argtypes = (_P, _P)
        self.gdi.DeleteObject.argtypes = (_P,)
        self.gdi.DeleteDC.argtypes = (_P,)
        for name, arguments in _SIGNATURES.items():
            getattr(self._plus, name).argtypes = arguments
        self._plus.GdiplusStartup.argtypes = (_P, _P, _P)
        self._plus.GdiplusShutdown.argtypes = (ctypes.c_size_t,)
        self._plus.GdiplusShutdown.restype = None

    def start(self) -> int:
        session = ctypes.c_size_t()
        settings = _Startup(1, None, False, False)
        if self._plus.GdiplusStartup(ctypes.byref(session), ctypes.byref(settings), None):
            raise AvatarError("The Windows drawing system could not be started.")
        return session.value

    def stop(self, session: int) -> None:
        self._plus.GdiplusShutdown(session)

    def call(self, name: str, *arguments: Any) -> None:
        if status := getattr(self._plus, name)(*arguments):
            raise AvatarError(f"The Windows drawing system failed ({name}: {status}).")

    def make(self, name: str, *arguments: Any) -> int:
        """Call a function that returns a new object in its last argument."""
        made = _P()
        self.call(name, *arguments, ctypes.byref(made))
        if not made.value:
            raise AvatarError(f"The Windows drawing system failed ({name}).")
        return made.value


class Painter:
    """Draws one character into a picture with a transparent background.

    Belongs to one thread, and must be closed. A new size needs a new painter.
    """

    def __init__(self, character: Character, height: int) -> None:
        self.character = character
        self.height = height
        self.width = max(1, round(height * character.size[0] / character.size[1]))
        self._scale = height / character.size[1]
        self._made: list[tuple[str, int]] = []  # What to free, newest last.
        self._brushes: dict[tuple[object, int], int] = {}
        self._pens: dict[tuple[int, int, float], int] = {}
        self._paths: dict[int, int] = {}  # Outlines that never change.
        self.dc = self._bitmap = self._before = self._session = None
        self._library = _Library()
        self._session = self._library.start()
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self) -> None:
        gdi = self._library.gdi
        self.dc = gdi.CreateCompatibleDC(None)
        info = _BitmapInfo(ctypes.sizeof(_BitmapInfo), self.width, -self.height, 1, 32)
        pixels = _P()
        self._bitmap = gdi.CreateDIBSection(
            self.dc, ctypes.byref(info), 0, ctypes.byref(pixels), None, 0
        )
        if not self.dc or not self._bitmap or not pixels.value:
            raise AvatarError("There is no memory for the picture.")
        self._pixels = pixels.value
        self._before = gdi.SelectObject(self.dc, self._bitmap)
        image = self._keep(
            "GdipDisposeImage",
            self._library.make(
                "GdipCreateBitmapFromScan0",
                self.width, self.height, self.width * 4, _PREMULTIPLIED_ARGB, self._pixels,
            ),
        )  # fmt: skip
        self._graphics = self._keep(
            "GdipDeleteGraphics", self._library.make("GdipGetImageGraphicsContext", image)
        )
        self._matrix = self._keep("GdipDeleteMatrix", self._library.make("GdipCreateMatrix"))
        self._library.call("GdipSetSmoothingMode", self._graphics, _ANTIALIAS)
        self._library.call("GdipSetPixelOffsetMode", self._graphics, _HALF_PIXEL)

    def _keep(self, how_to_free: str, made: int) -> int:
        self._made.append((how_to_free, made))
        return made

    def close(self) -> None:
        """Free everything. Safe to call twice."""
        if self._session is None:
            return
        for how, made in reversed(self._made):
            getattr(self._library._plus, how)(made)
        self._made.clear()
        gdi = self._library.gdi
        if self._before:
            gdi.SelectObject(self.dc, self._before)
        if self._bitmap:
            gdi.DeleteObject(self._bitmap)
        if self.dc:
            gdi.DeleteDC(self.dc)
        self.dc = self._bitmap = self._before = None
        self._library.stop(self._session)
        self._session = None

    def pixels(self) -> bytes:
        """Return the picture from the top left as blue, green, red, opacity (premultiplied)."""
        if self._session is None:
            raise AvatarError("The painter is closed.")
        return ctypes.string_at(self._pixels, self.width * self.height * 4)

    # Drawing

    def draw(self, pose: Pose) -> None:
        """Draw the character in this pose. The pose must be inside the limits."""
        if self._session is None:
            raise AvatarError("The painter is closed.")
        call, graphics = self._library.call, self._graphics
        call("GdipResetClip", graphics)
        call("GdipGraphicsClear", graphics, 0)
        groups = self._group_matrices(pose)
        base = groups[None]
        used: Matrix | None = None
        clip: int | None = None
        for index, shape in enumerate(self.character.shapes):
            opacity = 1.0 if shape.visible is None else pose[shape.visible]
            if opacity <= 0.004 or (shape.fill is None and shape.line is None):
                continue
            if shape.clip != clip:
                clip = shape.clip
                call("GdipResetClip", graphics)
                if clip is not None:
                    cut = self.character.shapes[clip]
                    used = self._place(_placed(groups.get(cut.group, base), cut, pose), used)
                    with _Outline(self, clip, cut, pose) as path:
                        call("GdipSetClipPath", graphics, path, _REPLACE)
            used = self._place(_placed(groups.get(shape.group, base), shape, pose), used)
            with _Outline(self, index, shape, pose) as path:
                if shape.fill is not None:
                    call("GdipFillPath", graphics, self._brush(shape.fill, opacity), path)
                if shape.line is not None:
                    pen = self._pen(shape.line, opacity, shape.width)
                    call("GdipDrawPath", graphics, pen, path)
        call("GdipFlush", graphics, 1)

    def _place(self, matrix: Matrix, used: Matrix | None) -> Matrix:
        if matrix != used:
            self._library.call("GdipSetMatrixElements", self._matrix, *matrix)
            self._library.call("GdipSetWorldTransform", self._graphics, self._matrix)
        return matrix

    def _group_matrices(self, pose: Pose) -> dict[str | None, Matrix]:
        whole: Matrix = (self._scale, 0.0, 0.0, self._scale, 0.0, 0.0)
        found: dict[str | None, Matrix] = {None: whole}
        for group in self.character.groups:
            found[group.name] = _joined(_group_matrix(group, pose), found[group.parent])
        return found

    def _path(self, points: tuple[float, ...] | list[float], kinds: bytes) -> int:
        count = len(kinds)
        array = (_F * (count * 2))(*points)
        return self._library.make("GdipCreatePath2", array, kinds, count, 1)

    def _brush(self, fill: Colour | Gradient, opacity: float) -> int:
        step = round(opacity * 255)
        key = (fill, step)
        if key not in self._brushes:
            if isinstance(fill, Gradient):
                start, end = _PointF(*fill.start), _PointF(*fill.end)
                colours = [_argb(colour, step) for colour in fill.colours]
                brush = self._library.make(
                    "GdipCreateLineBrush",
                    ctypes.byref(start), ctypes.byref(end), *colours, _TILE_FLIP_XY,
                )  # fmt: skip
            else:
                brush = self._library.make("GdipCreateSolidFill", _argb(fill, step))
            self._brushes[key] = self._keep("GdipDeleteBrush", brush)
        return self._brushes[key]

    def _pen(self, colour: Colour, opacity: float, width: float) -> int:
        key = (_argb(colour, round(opacity * 255)), 0, width)
        if key not in self._pens:
            pen = self._library.make("GdipCreatePen1", key[0], width, _WORLD_UNIT)
            self._pens[key] = self._keep("GdipDeletePen", pen)
            self._library.call("GdipSetPenLineJoin", pen, _ROUND)
            self._library.call("GdipSetPenLineCap197819", pen, _ROUND, _ROUND, _ROUND)
        return self._pens[key]


class _Outline:
    """The outline of a shape in a pose. One that never changes is made only once."""

    def __init__(self, painter: Painter, index: int, shape: Shape, pose: Pose) -> None:
        self._painter = painter
        self._own = bool(shape.targets)
        if self._own:
            self.path = painter._path(_shaped(shape, pose), shape.kinds)
            return
        if index not in painter._paths:
            made = painter._path(shape.points, shape.kinds)
            painter._paths[index] = painter._keep("GdipDeletePath", made)
        self.path = painter._paths[index]

    def __enter__(self) -> int:
        return self.path

    def __exit__(self, *_exc: object) -> None:
        if self._own:
            self._painter._library.call("GdipDeletePath", self.path)


def _argb(colour: Colour, step: int) -> int:
    return (colour[1] * step // 255) << 24 | colour[0]


def _shaped(shape: Shape, pose: Pose) -> list[float] | tuple[float, ...]:
    points: list[float] | tuple[float, ...] = shape.points
    for control, delta in shape.targets:
        if value := pose[control]:
            points = [p + value * d for p, d in zip(points, delta, strict=True)]
    return points


def _placed(matrix: Matrix, shape: Shape, pose: Pose) -> Matrix:
    x = sum(pose[control] * shift[0] for control, shift in shape.move)
    y = sum(pose[control] * shift[1] for control, shift in shape.move)
    return _joined((1.0, 0.0, 0.0, 1.0, x, y), matrix) if x or y else matrix


def _group_matrix(group: Group, pose: Pose) -> Matrix:
    x = sum(pose[control] * shift[0] for control, shift in group.move)
    y = sum(pose[control] * shift[1] for control, shift in group.move)
    angle = math.radians(sum(pose[control] * degrees for control, degrees in group.turn))
    wide = 1 + sum(pose[control] * part[0] for control, part in group.stretch)
    high = 1 + sum(pose[control] * part[1] for control, part in group.stretch)
    if not angle and not x and not y and wide == high == 1:
        return _IDENTITY
    cos, sin = math.cos(angle), math.sin(angle)
    a, b, c, d = cos * wide, sin * wide, -sin * high, cos * high
    px, py = group.pivot
    return a, b, c, d, px - a * px - c * py + x, py - b * px - d * py + y


def _joined(first: Matrix, then: Matrix) -> Matrix:
    a, b, c, d, e, f = first
    g, h, i, j, k, m = then
    return (
        a * g + b * i, a * h + b * j,
        c * g + d * i, c * h + d * j,
        e * g + f * i + k, e * h + f * j + m,
    )  # fmt: skip
