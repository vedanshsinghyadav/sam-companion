"""A picture in memory, and the checks before anything opens it."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from sam.pc_control.errors import PCControlError

MAX_BYTES = 60_000_000
# By their first bytes, because the ending of a name proves nothing.
_KINDS = (
    (b"\x89PNG\r\n\x1a\n", "PNG"), (b"\xff\xd8\xff", "JPEG"), (b"BM", "BMP"), (b"GIF8", "GIF"),
    (b"II*\0", "TIFF"), (b"MM\0*", "TIFF"),
)  # fmt: skip
PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")


@dataclass(frozen=True, slots=True)
class Picture:
    """The file as it is. Its content never appears in `repr`, so not in logs."""

    data: bytes = field(repr=False)

    @property
    def kind(self) -> str:
        if self.data[:4] == b"RIFF" and self.data[8:12] == b"WEBP":
            return "WEBP"
        return next((name for start, name in _KINDS if self.data.startswith(start)), "")


def checked(data: bytes) -> Picture:
    if not data:
        raise PCControlError("The picture is empty.")
    if len(data) > MAX_BYTES:
        raise PCControlError("The picture is too big for me.")
    picture = Picture(data)
    if not picture.kind:
        raise PCControlError(f"This is not a picture that I can read. I know {known()}.")
    return picture


def known() -> str:
    return ", ".join(sorted({name for _, name in _KINDS} | {"WEBP"}))


def from_pixels(pixels: bytes, width: int, height: int) -> Picture:
    """Put a header in front of raw pixels: blue, green, red, unused; from the top."""
    size = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    head = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    return Picture(head + size + pixels)


def from_clipboard_format(data: bytes) -> Picture:
    """Windows keeps copied pictures as a BMP file without its first 14 bytes."""
    if len(data) < 40:
        raise PCControlError("The copied picture is damaged.")
    head, bits, packing, colours = (
        struct.unpack_from("<I", data)[0], struct.unpack_from("<H", data, 14)[0],
        struct.unpack_from("<I", data, 16)[0], struct.unpack_from("<I", data, 32)[0],
    )  # fmt: skip
    if not 40 <= head <= 124 or bits not in (1, 4, 8, 16, 24, 32) or colours > 256:
        raise PCControlError("The copied picture is damaged.")
    table = 4 * (colours or (1 << bits if bits <= 8 else 0))
    masks = 12 if packing == 3 and head == 40 else 0
    start = 14 + head + masks + table
    return checked(struct.pack("<2sIHHI", b"BM", 14 + len(data), 0, 0, start) + data)
