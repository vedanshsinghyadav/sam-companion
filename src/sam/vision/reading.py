"""Text in a picture: who reads it, in which order, and how sure that is."""

from __future__ import annotations

import csv
import io
import os

# A fixed program that the user installed, with fixed arguments and no shell.
import subprocess  # nosec B404
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import median
from typing import Any, Protocol

from sam.pc_control.errors import CancelledError, PCControlError
from sam.pc_control.process import environment, find_program
from sam.vision.worker import Answer, Job, decoded, run_job

Box = tuple[int, int, int, int]  # Left, top, right, bottom, in pixels of the picture.
Stop = Callable[[], bool]
MAX_LINES = 2_000
MAX_LINE = 2_000
_SMALL = 11  # Pixels. Below that, letters look alike.
_JPEG_SIDE = 4_000


def _never() -> bool:
    return False


@dataclass(frozen=True, slots=True)
class Line:
    text: str = field(repr=False)
    box: Box
    confidence: float | None = None  # 0 to 1, or None if the reader does not tell.


@dataclass(frozen=True, slots=True)
class Reading:
    lines: tuple[Line, ...] = ()
    width: int = 0
    height: int = 0
    reader: str = ""
    language: str = ""
    pages: int = 1  # How many the file has. Only the first one is read.

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def confidence(self) -> float | None:
        known = [(line.confidence, len(line.text)) for line in self.lines]
        if not known or any(value is None for value, _ in known):
            return None
        return sum((value or 0) * size for value, size in known) / sum(size for _, size in known)

    @property
    def certainty(self) -> str:
        """Say how sure this is, without inventing a number."""
        if not self.lines:
            return "no text found"
        if (value := self.confidence) is not None:
            return f"{value:.0%} sure, by its own estimate"
        if median(line.box[3] - line.box[1] for line in self.lines) < _SMALL:
            return "unknown; the letters are very small, so please check the text"
        return "unknown; the reader gives no number"


class TextReader(Protocol):
    """Finds text in a picture. It gets the file as it is and must open it in its own process."""

    name: str

    def problem(self) -> str | None:
        """Say why it can't be used, or None."""
        ...

    def read(self, data: bytes, *, is_cancelled: Stop = _never) -> Reading: ...


def _clean(text: Any) -> str:
    text = " ".join(str(text)[:MAX_LINE].split())
    return "".join(c for c in text if c.isprintable() or c in "\u200c\u200d").strip()


def to_reading(answer: Answer, reader: str) -> Reading:
    """Check what the helper found. It worked on an unknown file, so nothing is taken for true."""
    lines = []
    try:
        found = answer.get("lines") or []
        for item in (found if isinstance(found, list) else [found])[:MAX_LINES]:
            left, top, right, bottom = (int(value) for value in item["box"])
            if text := _clean(item["text"]):
                lines.append(Line(text, (left, top, right, bottom)))
        size = int(answer["width"]), int(answer["height"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise PCControlError("The picture could not be read.") from None
    pages = answer.get("pages")
    return Reading(
        tuple(in_order(lines)), *size, reader, _clean(answer.get("language", "")),
        pages if isinstance(pages, int) else 1,
    )  # fmt: skip


class WindowsReader:
    """The text recognition that comes with Windows. It knows no Hindi."""

    name = "Windows"

    def __init__(self, job: Job = run_job) -> None:
        self._job = job

    def problem(self) -> str | None:
        return None

    def read(self, data: bytes, *, is_cancelled: Stop = _never) -> Reading:
        return to_reading(self._job({"job": "read"}, data, is_cancelled=is_cancelled)[0], self.name)


class TesseractReader:
    """Tesseract, if the user installed it. Reads Hindi and English, and tells how sure it is."""

    name = "Tesseract"

    def __init__(
        self, command: Sequence[str] = (), job: Job = run_job, *, timeout_s: float = 60.0
    ) -> None:
        self._command, self._job, self._timeout_s = list(command), job, timeout_s
        self._languages: list[str] | None = None

    def _program(self) -> list[str]:
        if self._command:
            return self._command
        usual = Path(os.environ.get("PROGRAMFILES", "C:\\"), "Tesseract-OCR", "tesseract.exe")
        found = usual if usual.is_file() else find_program("tesseract")
        return [str(found)] if found else []

    def problem(self) -> str | None:
        if not self._program():
            return "Tesseract is not installed, so I can't read Hindi in pictures."
        if self._languages is None:
            listed = self._run(["--list-langs"]).decode("utf-8", "replace").split()
            self._languages = [name for name in ("hin", "eng") if name in listed]
        if "hin" not in self._languages:
            return "Tesseract is installed without Hindi."
        return None

    def read(self, data: bytes, *, is_cancelled: Stop = _never) -> Reading:
        if problem := self.problem():
            raise PCControlError(problem)
        # The helper opens the unknown file and makes a new, plain one.
        job = {"job": "jpeg", "side": _JPEG_SIDE}
        clean = decoded(self._job(job, data, is_cancelled=is_cancelled)[0])
        languages = "+".join(self._languages or ())
        table = self._run(["stdin", "stdout", "-l", languages, "tsv"], clean, is_cancelled)
        return _from_table(table.decode("utf-8", "replace"), self.name, languages)

    def _run(self, arguments: Sequence[str], data: bytes = b"", stop: Stop = _never) -> bytes:
        process = subprocess.Popen(  # noqa: S603  # nosec B603
            [*self._program(), *arguments],
            env=environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        end, first = time.monotonic() + self._timeout_s, data
        try:
            while True:
                try:
                    output, _ = process.communicate(first, timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    first = b""  # Python keeps the rest itself and refuses to get it twice.
                    if stop():
                        raise CancelledError("Stopped, as you asked.") from None
                    if time.monotonic() > end:
                        raise PCControlError("It took too long, so I stopped.") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode:
            raise PCControlError("Tesseract could not read the picture.")
        return output


def _from_table(table: str, reader: str, language: str) -> Reading:
    """Put the words of Tesseract's table together to lines."""
    words: dict[tuple[str, ...], list[tuple[str, Box, float]]] = {}
    width = height = 0
    try:
        for row in csv.DictReader(io.StringIO(table), delimiter="\t", quoting=csv.QUOTE_NONE):
            left, top = int(row["left"]), int(row["top"])
            box = (left, top, left + int(row["width"]), top + int(row["height"]))
            if row["level"] == "1":
                width, height = box[2], box[3]
            if row["level"] == "5" and (text := _clean(row["text"])):
                place = (row["block_num"], row["par_num"], row["line_num"])
                sure = min(1.0, max(0.0, float(row["conf"]) / 100))
                words.setdefault(place, []).append((text, box, sure))
    except (KeyError, TypeError, ValueError):
        raise PCControlError("Tesseract gave an answer that I don't understand.") from None
    lines = [
        Line(
            " ".join(text for text, _, _ in found)[:MAX_LINE],
            (min(b[0] for _, b, _ in found), min(b[1] for _, b, _ in found),
             max(b[2] for _, b, _ in found), max(b[3] for _, b, _ in found)),
            sum(sure for _, _, sure in found) / len(found),
        )
        for found in list(words.values())[:MAX_LINES]
    ]  # fmt: skip
    return Reading(tuple(in_order(lines)), width, height, reader, language)


def is_hindi(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum("\u0900" <= c <= "\u097f" for c in letters) > len(letters) / 5


class BestReader:
    """English from Windows. Tesseract takes over if it is there and finds Hindi."""

    name = "best"

    def __init__(self, windows: TextReader, hindi: TextReader) -> None:
        self._windows, self._hindi = windows, hindi

    def problem(self) -> str | None:
        return self._windows.problem()

    def read(self, data: bytes, *, is_cancelled: Stop = _never) -> Reading:
        first = self._windows.read(data, is_cancelled=is_cancelled)
        if self._hindi.problem() is not None:
            return first
        try:
            second = self._hindi.read(data, is_cancelled=is_cancelled)
        except CancelledError:
            raise
        except PCControlError:
            return first
        sure = (second.confidence or 0) >= 0.5
        return second if sure and is_hindi(second.text) else first


# Reading order


def in_order(lines: Sequence[Line]) -> list[Line]:
    """Columns one after the other, but the cells of a table row next to each other."""
    if len(lines) < 2:
        return list(lines)
    high = max(1.0, median(line.box[3] - line.box[1] for line in lines))
    return _cut(list(lines), high, 0)


def _cut(lines: list[Line], high: float, depth: int) -> list[Line]:
    if len(lines) < 2 or depth > 40:
        return _rows(lines, high)
    if columns := _split(lines, 0, 1.5 * high):
        left, right = columns
        if min(len(left), len(right)) >= 3 and not _is_table(left, right, high):
            return _cut(left, high, depth + 1) + _cut(right, high, depth + 1)
    if parts := _split(lines, 1, 0.8 * high):
        return _cut(parts[0], high, depth + 1) + _cut(parts[1], high, depth + 1)
    return _rows(lines, high)


def _split(lines: list[Line], axis: int, least: float) -> tuple[list[Line], list[Line]] | None:
    """Divide at the widest empty strip: axis 0 is a column, 1 is a row."""
    ordered = sorted(lines, key=lambda line: line.box[axis])
    best, place, end = least, 0, ordered[0].box[axis + 2]
    for number, line in enumerate(ordered[1:], 1):
        if line.box[axis] - end > best:
            best, place = line.box[axis] - end, number
        end = max(end, line.box[axis + 2])
    return (ordered[:place], ordered[place:]) if place else None


def _is_table(left: list[Line], right: list[Line], high: float) -> bool:
    """Short texts that stand at the same height belong together, such as a name and its value."""
    if median(len(line.text) for line in (*left, *right)) > 25:
        return False
    tops = [line.box[1] for line in right]
    level = sum(any(abs(line.box[1] - top) < high / 2 for top in tops) for line in left)
    return level >= 0.6 * min(len(left), len(right))


def _rows(lines: list[Line], high: float) -> list[Line]:
    rows: list[list[Line]] = []
    for line in sorted(lines, key=lambda line: line.box[1] + line.box[3]):
        middle = (line.box[1] + line.box[3]) / 2
        if rows and middle - (rows[-1][0].box[1] + rows[-1][0].box[3]) / 2 < high / 2:
            rows[-1].append(line)
        else:
            rows.append([line])
    return [line for row in rows for line in sorted(row, key=lambda line: line.box[0])]


def joined(readings: Sequence[Reading]) -> Reading:
    """Several pages as one reading, with a line before each page."""
    if len(readings) == 1:
        return readings[0]
    lines: list[Line] = []
    for number, reading in enumerate(readings, 1):
        sure = reading.confidence
        lines += [Line(f"[Page {number}]", (0, 0, 0, 0), sure), *reading.lines]
    return replace(readings[0], lines=tuple(lines))
