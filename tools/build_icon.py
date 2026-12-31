"""Draw SAM's icons from Samriddhi's figure. Needed only if the figure changes.

`sam-live.ico` has a yellow dot. It stands by the clock while SAM hears or sees something.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sam.avatar.expressions import Expression  # noqa: E402
from sam.desktop.portrait import bust  # noqa: E402
from sam.desktop.theme import LIGHT, rgb  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


def _png(size: int, colors: bytes, opacity: bytes) -> bytes:
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(y * size, (y + 1) * size):
            rows += colors[x * 3 : x * 3 + 3] + bytes((opacity[x],))

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(
            ">I", zlib.crc32(kind + data)
        )  # fmt: skip

    head = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head)
            + part(b"IDAT", zlib.compress(bytes(rows), 9)) + part(b"IEND", b""))  # fmt: skip


def _bitmap(size: int, colors: bytes, opacity: bytes) -> bytes:
    out = bytearray(struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0))
    for y in reversed(range(size)):
        for x in range(y * size, (y + 1) * size):
            red, green, blue = colors[x * 3 : x * 3 + 3]
            out += bytes((blue, green, red, opacity[x]))
    row = (size + 31) // 32 * 4
    return bytes(out) + bytes(row * size)  # The old mask; the opacity is used instead.


def _dot(size: int, colors: bytearray, opacity: bytearray) -> None:
    """A yellow dot with a dark rim at the bottom right."""
    middle, radius = size * 0.72, size * 0.27
    for y in range(size):
        for x in range(size):
            away = ((x + 0.5 - middle) ** 2 + (y + 0.5 - middle) ** 2) ** 0.5
            place = y * size + x
            for edge, color in ((radius, rgb(LIGHT.side)), (radius * 0.76, rgb(LIGHT.live))):
                seen = min(1.0, max(0.0, edge - away + 0.5))
                for part in range(3):
                    old = colors[place * 3 + part]
                    colors[place * 3 + part] = round(old + (color[part] - old) * seen)
                opacity[place] = max(opacity[place], round(255 * seen))


def draw(name: str, sizes: tuple[int, ...], *, live: bool) -> None:
    pictures = []
    for size in sizes:
        colors, opacity = bust(size, Expression.SMILING, LIGHT.accent)
        if live:
            _dot(size, colors, opacity)
        make = _png if size == 256 else _bitmap
        pictures.append(make(size, bytes(colors), bytes(opacity)))
    out = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    place = 6 + 16 * len(sizes)
    for size, data in zip(sizes, pictures, strict=True):
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), place)
        place += len(data)
    target = ROOT / "src" / "sam" / "desktop" / name
    target.write_bytes(bytes(out) + b"".join(pictures))
    print(f"{target}: {target.stat().st_size} bytes")


def main() -> None:
    draw("sam.ico", SIZES, live=False)
    draw("sam-live.ico", SIZES[:-2], live=True)


if __name__ == "__main__":
    main()
