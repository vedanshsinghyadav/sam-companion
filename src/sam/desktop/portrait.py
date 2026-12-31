"""Samriddhi's face as a still picture for the window. The avatar draws her; this only frames it."""

from __future__ import annotations

from pathlib import Path

from sam.avatar.character import load_character
from sam.avatar.expressions import FACES, STATE_FACES, AvatarState, Expression
from sam.avatar.gdiplus import Painter
from sam.avatar.pose import limited
from sam.desktop.theme import rgb

CHARACTER = Path(__file__).parents[1] / "avatar" / "characters" / "samriddhi"
# The head and shoulders, in the coordinates of the drawing (400 x 530).
_LEFT, _TOP, _SIZE = 46.0, 34.0, 308.0


def bust(size: int, face: Expression, disc: str) -> tuple[bytearray, bytearray]:
    """Draw her in a round frame. Returns the colors (RGB) and the opacity of every pixel."""
    painter = Painter(load_character(CHARACTER), max(1, round(530 * size / _SIZE)))
    try:
        painter.draw(limited(dict(FACES[face])))
        pixels, width = painter.pixels(), painter.width
    finally:
        painter.close()
    scale, back = size / _SIZE, rgb(disc)
    left, top, middle = round(_LEFT * scale), round(_TOP * scale), size / 2
    colors, opacity = bytearray(), bytearray()
    for y in range(size):
        row = ((y + top) * width + left) * 4
        for x in range(size):
            blue, green, red, seen = pixels[row + x * 4 : row + x * 4 + 4]
            rest = 255 - seen
            colors += bytes(
                (red + back[0] * rest // 255, green + back[1] * rest // 255,
                 blue + back[2] * rest // 255)
            )  # fmt: skip
            away = ((x + 0.5 - middle) ** 2 + (y + 0.5 - middle) ** 2) ** 0.5
            opacity.append(round(255 * min(1.0, max(0.0, middle - away))))
    return colors, opacity


def as_ppm(size: int, face: Expression, disc: str, back: str) -> bytes:
    """The picture on a plain background, in the simplest format that Tk reads."""
    colors, opacity = bust(size, face, disc)
    behind = rgb(back)
    out = bytearray(f"P6 {size} {size} 255\n".encode())
    for place, seen in enumerate(opacity):
        for part in range(3):
            front = colors[place * 3 + part]
            out.append((front * seen + behind[part] * (255 - seen)) // 255)
    return bytes(out)


def face_of(state: AvatarState) -> Expression:
    return Expression.SMILING if state is AvatarState.IDLE else STATE_FACES[state]
