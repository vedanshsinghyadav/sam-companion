"""Characters: a folder with one `character.json` that describes a figure in layers.

A character is data only. It cannot name other files, addresses, or code, and everything in
it is checked before anything is drawn.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sam.avatar.errors import CharacterError
from sam.avatar.pose import CONTROLS
from sam.core.config import CHARACTER_NAME_RE as NAME_RE

FORMAT = 1
FILE_NAME = "character.json"
BUILT_IN_DIR = Path(__file__).with_name("characters")

MAX_BYTES = 1_000_000
MAX_SHAPES = 400
MAX_POINTS = 20_000  # Of all shapes together, with their targets.
_LIMIT = 10_000.0  # No coordinate is farther out than this.

START, LINE, CURVE, CLOSE = 0, 1, 3, 0x80  # The point types of GDI+.
_COLOUR_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\Z")
_PATH_RE = re.compile(r"[MLCZ]|-?\d{1,5}(?:\.\d{1,4})?|[\s,]+")
_ID_RE = re.compile(r"[a-z][a-z0-9_]{0,30}\Z")
_SHAPE_KEYS = {
    "id", "group", "path", "to", "move", "fill", "line", "width", "clip", "opacity", "mirror"
}  # fmt: skip

Vector = tuple[float, float]
Colour = tuple[int, int]  # 0xRRGGBB and opacity 0-255


@dataclass(frozen=True, slots=True)
class Gradient:
    start: Vector
    end: Vector
    colours: tuple[Colour, Colour]


@dataclass(frozen=True, slots=True)
class Group:
    """Shapes that move together, such as the head."""

    name: str
    parent: str | None
    pivot: Vector
    move: tuple[tuple[str, Vector], ...]  # Shift for a control value of 1.
    turn: tuple[tuple[str, float], ...]  # Degrees for a control value of 1.
    stretch: tuple[tuple[str, Vector], ...]  # Added to the scale for a control value of 1.


@dataclass(frozen=True, slots=True)
class Shape:
    group: str | None
    points: tuple[float, ...]  # x and y in turn.
    kinds: bytes
    targets: tuple[tuple[str, tuple[float, ...]], ...]  # Difference to `points` at value 1.
    move: tuple[tuple[str, Vector], ...]
    fill: Colour | Gradient | None
    line: Colour | None
    width: float
    clip: int | None  # Index of the shape that this one is cut to.
    visible: str | None  # The control that fades it in; None means always visible.


@dataclass(frozen=True, slots=True)
class Character:
    name: str
    title: str
    author: str
    licence: str
    size: Vector
    groups: tuple[Group, ...]  # Parents first.
    shapes: tuple[Shape, ...]  # From back to front.


def find_character(name: str, own_dir: Path) -> Path:
    """Return the folder of a character. The user's own characters cannot replace built-in ones."""
    if not NAME_RE.match(name):
        raise CharacterError("A character name has only lower-case letters, digits, and '_'.")
    for base in (BUILT_IN_DIR, own_dir):
        folder = base / name
        if (folder / FILE_NAME).is_file():
            return folder
    raise CharacterError(f"There is no character '{name}'. See: sam avatar status")


def available_characters(own_dir: Path) -> list[str]:
    """List the names of all characters. Reads none of them."""
    found = set()
    for base in (BUILT_IN_DIR, own_dir):
        if base.is_dir():
            found |= {
                folder.name
                for folder in base.iterdir()
                if NAME_RE.match(folder.name) and (folder / FILE_NAME).is_file()
            }
    return sorted(found)


def load_character(folder: Path) -> Character:
    """Read and check a character."""
    path = folder / FILE_NAME
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
    except OSError as exc:
        raise CharacterError(f"The character could not be read ({type(exc).__name__}).") from exc
    if len(raw) > MAX_BYTES:
        raise CharacterError(f"The character file is larger than {MAX_BYTES:,} bytes.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise CharacterError("The character file is not valid JSON.") from exc
    return parse_character(data, name=folder.name)


def parse_character(data: Any, *, name: str) -> Character:
    top = _object(data, "character", {"format", "title", "author", "licence", "size", "groups",
                                      "shapes"})  # fmt: skip
    if top.get("format") != FORMAT:
        raise CharacterError(f"format must be {FORMAT}.")
    size = _vector(top.get("size"), "size")
    if not all(50 <= side <= 4_000 for side in size) or not 0.25 <= size[0] / size[1] <= 4:
        raise CharacterError("size must be 50 to 4000, and not longer than four times its width.")
    groups = _groups(top.get("groups", {}))
    shapes = _shapes(top.get("shapes"), {group.name for group in groups}, size[0])
    texts = {key: _text(top.get(key), key) for key in ("title", "author", "licence")}
    return Character(name=name, size=size, groups=groups, shapes=shapes, **texts)


def _groups(data: Any) -> tuple[Group, ...]:
    if not isinstance(data, dict) or len(data) > 50:
        raise CharacterError("groups must be an object with at most 50 entries.")
    found: dict[str, Group] = {}
    for name, value in data.items():
        where = f"group '{str(name)[:30]}'"
        if not _ID_RE.match(name):
            raise CharacterError(f"{where}: this name is not allowed.")
        group = _object(value, where, {"parent", "pivot", "move", "turn", "stretch"})
        parent = group.get("parent")
        if parent is not None and (not isinstance(parent, str) or parent not in found):
            raise CharacterError(f"{where}: the parent must be a group above it.")
        found[name] = Group(
            name=name,
            parent=parent,
            pivot=_vector(group.get("pivot", [0, 0]), where),
            move=_vectors(group.get("move", {}), where),
            turn=tuple(
                (key, _number(number, where, 180.0))
                for key, number in _controls(group.get("turn", {}), where)
            ),
            stretch=_vectors(group.get("stretch", {}), where, 0.5),
        )
    return tuple(found.values())


def _shapes(data: Any, groups: set[str], width: float) -> tuple[Shape, ...]:
    if not isinstance(data, list) or not data:
        raise CharacterError("shapes must be a list with at least one entry.")
    shapes: list[Shape] = []
    ids: dict[str, int] = {}
    total = 0
    for number, value in enumerate(data[: MAX_SHAPES + 1], start=1):
        where = f"shape {number}"
        entry = _object(value, where, _SHAPE_KEYS)
        for mirrored in (False, True) if entry.get("mirror") is True else (False,):
            shape = _shape(entry, where, groups, ids, width if mirrored else None)
            total += len(shape.points) // 2 * (1 + len(shape.targets))
            if len(shapes) >= MAX_SHAPES or total > MAX_POINTS:
                raise CharacterError(
                    f"A character may have at most {MAX_SHAPES} shapes and {MAX_POINTS:,} points."
                )
            if (own := entry.get("id")) is not None:
                own = f"{own}~" if mirrored else own
                if not isinstance(own, str) or not _ID_RE.match(own.rstrip("~")) or own in ids:
                    raise CharacterError(f"{where}: this id is not allowed or used twice.")
                ids[own] = len(shapes)
            shapes.append(shape)
    return tuple(shapes)


def _shape(
    entry: dict[str, Any], where: str, groups: set[str], ids: dict[str, int], flip: float | None
) -> Shape:
    group = entry.get("group")
    if group is not None and (not isinstance(group, str) or group not in groups):
        raise CharacterError(f"{where}: unknown group.")
    points, kinds = parse_path(entry.get("path"), where)
    targets = []
    for control, text in _controls(entry.get("to", {}), where):
        other, other_kinds = parse_path(text, where)
        if other_kinds != kinds:
            raise CharacterError(f"{where}: the '{control}' path must have the same commands.")
        targets.append((control, tuple(b - a for a, b in zip(points, other, strict=True))))
    if flip is not None:
        points = _mirrored(points, flip)
        targets = [(control, _mirrored(delta, 0.0)) for control, delta in targets]
    clip = entry.get("clip")
    if clip is not None:
        if isinstance(clip, str) and flip is not None and f"{clip}~" in ids:
            clip = f"{clip}~"
        if not isinstance(clip, str) or clip not in ids:
            raise CharacterError(f"{where}: clip must be the id of a shape above it.")
    visible = entry.get("opacity")
    if visible is not None and visible not in CONTROLS:
        raise CharacterError(f"{where}: opacity must be the name of a control.")
    fill, line = entry.get("fill"), entry.get("line")
    if fill is None and line is None and "id" not in entry:
        raise CharacterError(f"{where}: it has neither a fill nor a line.")
    if not isinstance(entry.get("mirror", False), bool):
        raise CharacterError(f"{where}: mirror must be true or false.")
    width = _number(entry.get("width", 1.0), where, 100.0)
    if width <= 0:
        raise CharacterError(f"{where}: width must be above 0.")
    return Shape(
        group=group,
        points=points,
        kinds=kinds,
        targets=tuple(targets),
        move=_vectors(entry.get("move", {}), where),
        fill=None if fill is None else _fill(fill, where, flip),
        line=None if line is None else _colour(line, where),
        width=width,
        clip=None if clip is None else ids[clip],
        visible=visible,
    )


def parse_path(text: Any, where: str) -> tuple[tuple[float, ...], bytes]:
    """Read an outline with the SVG commands M, L, C, and Z in absolute coordinates."""
    if not isinstance(text, str) or len(text) > 50_000 or _PATH_RE.sub("", text):
        raise CharacterError(f"{where}: a path may only have M, L, C, Z, and plain numbers.")
    points: list[float] = []
    kinds = bytearray()
    command = ""
    numbers: list[float] = []
    needed = {"M": 2, "L": 2, "C": 6}
    for letter in re.findall(r"[MLCZ]|-?\d+(?:\.\d+)?", text):
        if letter in ("M", "L", "C", "Z"):
            if numbers or (not kinds and letter != "M"):
                raise CharacterError(f"{where}: the path is not complete.")
            command = letter
            if letter == "Z":
                kinds[-1] |= CLOSE
            continue
        if command not in needed or (kinds and kinds[-1] & CLOSE and command != "M"):
            raise CharacterError(f"{where}: the path has a number in the wrong place.")
        value = float(letter)
        if abs(value) > _LIMIT:
            raise CharacterError(f"{where}: a coordinate is too large.")
        numbers.append(value)
        if len(numbers) == needed[command]:
            points += numbers
            numbers = []
            if command == "C":
                kinds += bytes([CURVE] * 3)
            else:
                kinds.append(START if command == "M" else LINE)
                command = "L" if command == "M" else command
    if numbers or len(kinds) < 2:
        raise CharacterError(f"{where}: the path is not complete.")
    return tuple(points), bytes(kinds)


def _mirrored(points: tuple[float, ...], width: float) -> tuple[float, ...]:
    return tuple(width - v if i % 2 == 0 else v for i, v in enumerate(points))


def _fill(data: Any, where: str, flip: float | None) -> Colour | Gradient:
    if not isinstance(data, dict):
        return _colour(data, where)
    _object(data, where, {"from", "to", "colours"})
    colours = data.get("colours")
    if not isinstance(colours, list) or len(colours) != 2:
        raise CharacterError(f"{where}: a gradient needs two colours.")
    start, end = _vector(data.get("from"), where), _vector(data.get("to"), where)
    if math.dist(start, end) < 0.1:
        raise CharacterError(f"{where}: a gradient needs two different points.")
    if flip is not None:
        start, end = (flip - start[0], start[1]), (flip - end[0], end[1])
    return Gradient(start, end, (_colour(colours[0], where), _colour(colours[1], where)))


def _colour(data: Any, where: str) -> Colour:
    if not isinstance(data, str) or not _COLOUR_RE.match(data):
        raise CharacterError(f"{where}: a colour looks like #rrggbb or #rrggbbaa.")
    return int(data[1:7], 16), int(data[7:] or "ff", 16)


def _object(data: Any, where: str, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CharacterError(f"{where}: must be an object.")
    if unknown := set(data) - allowed:
        raise CharacterError(f"{where}: unknown entry '{str(sorted(unknown)[0])[:30]}'.")
    return data


def _controls(data: Any, where: str) -> list[tuple[str, Any]]:
    if not isinstance(data, dict) or set(data) - set(CONTROLS):
        raise CharacterError(f"{where}: unknown control. Known: {', '.join(CONTROLS)}.")
    return list(data.items())


def _vectors(data: Any, where: str, limit: float = _LIMIT) -> tuple[tuple[str, Vector], ...]:
    return tuple((key, _vector(value, where, limit)) for key, value in _controls(data, where))


def _vector(data: Any, where: str, limit: float = _LIMIT) -> Vector:
    if not isinstance(data, list) or len(data) != 2:
        raise CharacterError(f"{where}: expected two numbers.")
    return _number(data[0], where, limit), _number(data[1], where, limit)


def _number(data: Any, where: str, limit: float) -> float:
    if isinstance(data, bool) or not isinstance(data, (int, float)) or not abs(data) <= limit:
        raise CharacterError(f"{where}: expected a number up to {limit:g}.")
    return float(data)


def _text(data: Any, where: str) -> str:
    if not isinstance(data, str) or not data.strip() or len(data) > 200 or not data.isprintable():
        raise CharacterError(f"{where} must be a short text.")
    return data.strip()
