"""Character files: the built-in one, and everything that must be refused."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from sam.avatar.character import (
    BUILT_IN_DIR,
    MAX_BYTES,
    available_characters,
    find_character,
    load_character,
    parse_character,
    parse_path,
)
from sam.avatar.errors import CharacterError
from sam.avatar.pose import CONTROLS

SQUARE = "M 10 10 L 90 10 L 90 90 Z"
SMALL: dict[str, Any] = {
    "format": 1, "title": "Test", "author": "Nobody", "licence": "None", "size": [100, 100],
    "groups": {"head": {"pivot": [50, 50], "turn": {"tilt": 5}}},
    "shapes": [{"id": "eye", "group": "head", "path": SQUARE, "fill": "#ff0000"}],
}  # fmt: skip


def _with(**changes: Any) -> dict[str, Any]:
    return copy.deepcopy(SMALL) | changes


def _shape(**changes: Any) -> dict[str, Any]:
    return _with(shapes=[{"path": SQUARE, "fill": "#ff0000"} | changes])


def test_the_built_in_character_is_complete() -> None:
    character = load_character(BUILT_IN_DIR / "samriddhi")
    assert character.licence and character.author
    used = {control for shape in character.shapes for control, _ in shape.targets + shape.move}
    used |= {shape.visible for shape in character.shapes if shape.visible}
    for group in character.groups:
        used |= {control for control, _ in group.move + group.turn + group.stretch}
    assert used == set(CONTROLS), "every control does something"


def test_a_mirrored_shape_uses_the_mirrored_clip() -> None:
    data = _with(
        shapes=[
            {"id": "eye", "path": SQUARE, "fill": "#ffffff", "mirror": True},
            {"path": SQUARE, "to": {"blink": "M 20 10 L 90 10 L 90 90 Z"}, "fill": "#000000",
             "clip": "eye", "mirror": True},
        ]
    )  # fmt: skip
    shapes = parse_character(data, name="t").shapes
    assert [shape.clip for shape in shapes] == [None, None, 0, 1]
    assert shapes[3].points[:2] == (90.0, 10.0)
    assert shapes[3].targets[0][1][:2] == (-10.0, 0.0), "movement is mirrored too"


def test_paths() -> None:
    points, kinds = parse_path("M 0 0 C 1 2 3 4 5 6 L 7.5 -8 Z", "x")
    assert points == (0, 0, 1, 2, 3, 4, 5, 6, 7.5, -8)
    assert kinds == bytes([0, 3, 3, 3, 1 | 0x80])


@pytest.mark.parametrize(
    "path",
    ["", "M", "M 0 0", "L 0 0 L 1 1", "M 0 0 C 1 2 3", "M 0 0 L 1 1 Z 5 5", "Z", "0 0 M 1 1",
     "M 0 0 L 99999 0", "m 0 0 l 1 1", "M 0 0 L 1e9 0", "M 0 0 L nan 0", "url(x)", None, 7,
     "M 0 0 A 1 1 0 0 0 1 1"],
)  # fmt: skip
def test_bad_paths(path: Any) -> None:
    with pytest.raises(CharacterError):
        parse_path(path, "x")


@pytest.mark.parametrize(
    "data",
    [
        [], None, {}, _with(format=2), _with(size=[100]), _with(size=[1, 1]),
        _with(size=[4000, 100]), _with(size=[True, 100]), _with(title=""), _with(licence="a\nb"),
        _with(script="print(1)"), _with(shapes=[]), _with(shapes={}), _with(shapes=[1]),
        _with(groups=[]), _with(groups={"a": {"parent": "b"}, "b": {}}),
        _with(groups={"a": {"parent": "a"}}), _with(groups={"A!": {}}),
        _with(groups={"head": {"turn": {"tilt": 1e9}}}),
        _shape(fill="red"), _shape(fill="#12345"), _shape(fill=None), _shape(line="url(#a)"),
        _shape(group="nobody"), _shape(clip="nobody"), _shape(opacity="nobody"),
        _shape(image="C:/secret.png"), _shape(mirror="yes"), _shape(width=0), _shape(width=-1),
        _shape(to={"nobody": SQUARE}), _shape(to={"blink": "M 0 0 L 1 1"}),
        _shape(move={"gaze_x": [1]}), _shape(move={"gaze_x": [float("nan"), 0]}),
        _shape(move={"gaze_x": [float("inf"), 0]}),
        _shape(fill={"from": [0, 0], "to": [0, 0], "colours": ["#ffffff", "#000000"]}),
        _shape(fill={"from": [0, 0], "to": [9, 9], "colours": ["#ffffff"]}),
        _with(shapes=[{"id": "a", "path": SQUARE}, {"id": "a", "path": SQUARE}]),
        _with(shapes=[{"path": SQUARE, "fill": "#ffffff"}] * 401),
        _with(shapes=[{"path": "M 0 0" + " L 1 1" * 7_000, "fill": "#ffffff"}] * 3),
    ],
)  # fmt: skip
def test_bad_characters(data: Any) -> None:
    with pytest.raises(CharacterError):
        parse_character(data, name="t")


@pytest.mark.parametrize(
    "raw", [b"", b"{", b"\xff\xfe\x00", b"[" * 100_000, b" " * (MAX_BYTES + 1), b"\x00" * 9]
)
def test_bad_files(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / "character.json").write_bytes(raw)
    with pytest.raises(CharacterError):
        load_character(tmp_path)


def test_own_characters_are_found_but_cannot_replace_the_built_in_one(tmp_path: Path) -> None:
    for name in ("mine", "samriddhi", "Bad Name", "empty"):
        (tmp_path / name).mkdir()
        if name != "empty":
            (tmp_path / name / "character.json").write_text(json.dumps(SMALL), encoding="utf-8")
    assert available_characters(tmp_path) == ["mine", "samriddhi"]
    assert load_character(find_character("mine", tmp_path)).title == "Test"
    assert find_character("samriddhi", tmp_path).parent == BUILT_IN_DIR
    assert available_characters(tmp_path / "missing") == ["samriddhi"]


@pytest.mark.parametrize("name", ["../x", "a/b", "C:", "", "nobody", "a" * 40, "mine\n", "."])
def test_names_never_become_paths(tmp_path: Path, name: str) -> None:
    with pytest.raises(CharacterError):
        find_character(name, tmp_path)
