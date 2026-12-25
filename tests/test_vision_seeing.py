"""V10.1, V10.2, V10.3, V10.5: pictures, one look at a window, text recognition, documents."""

from __future__ import annotations

import base64
import os
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pc_fakes import Desk
from sam.pc_control.errors import CancelledError, NotAllowedError, PCControlError, UncertainError
from sam.pc_control.model import Risk, Status
from sam.pc_control.policy import AREAS, Policy
from sam.vision import capture, worker
from sam.vision.eyes import Eyes, Look
from sam.vision.pictures import Picture, checked, from_clipboard_format, from_pixels
from sam.vision.reading import (
    BestReader,
    Line,
    Reading,
    TesseractReader,
    WindowsReader,
    in_order,
    is_hindi,
    to_reading,
)
from vision_fakes import SECRET, FakeWorker, TextWindow, pdf, png


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Iterator[TextWindow]:
    """A window of the test itself, and the only one that SAM can see."""
    with TextWindow(text="Setup failed with error 0x80070005") as shown:
        found = [capture.Window(shown.handle, os.getpid(), shown.title, "C:\\x\\installer.exe")]
        monkeypatch.setattr(capture, "visible_windows", lambda: found)
        monkeypatch.setattr("sam.vision.elements.exe_of", lambda pid: "C:\\x\\installer.exe")
        yield shown


def _answer(*lines: str, **more: Any) -> dict[str, Any]:
    shown = [{"text": t, "box": [10, 20 * n, 200, 20 * n + 15]} for n, t in enumerate(lines)]
    return {"lines": shown, "width": 300, "height": 200, "language": "en-US"} | more


# Pictures


def test_a_picture_is_known_by_its_content_not_its_name() -> None:
    assert checked(png()).kind == "PNG"
    assert checked(b"RIFF0000WEBPxx").kind == "WEBP"
    for data, words in ((b"", "empty"), (b"MZ\x90 a program", "not a picture")):
        with pytest.raises(PCControlError, match=words):
            checked(data)


def test_a_picture_never_shows_in_a_log() -> None:
    picture = Picture(SECRET.encode())
    look = Look("a window", Reading((Line(SECRET, (0, 0, 1, 1)),)), picture)
    assert SECRET not in repr(picture) + repr(look)


def test_pixels_get_a_correct_header() -> None:
    data = from_pixels(b"\1\2\3\0" * 6, 3, 2).data
    assert struct.unpack_from("<I", data, 2)[0] == len(data)
    assert struct.unpack_from("<ii", data, 18) == (3, -2)


@pytest.mark.parametrize(
    "data", [b"", b"\0" * 39, b"\xff" * 60, struct.pack("<I", 40) + b"\7" * 60]
)
def test_a_damaged_copied_picture_is_refused(data: bytes) -> None:
    with pytest.raises(PCControlError, match="damaged"):
        from_clipboard_format(data)


# The helper process


def test_the_helper_reads_and_makes_pictures() -> None:
    wide = png(640, 320)
    answer = worker.run_job({"job": "read"}, wide)[0]
    assert (answer["width"], answer["height"]) == (640, 320)
    small = worker.decoded(worker.run_job({"job": "jpeg", "side": 100}, wide)[0])
    assert small.startswith(b"\xff\xd8\xff")


@pytest.mark.parametrize(
    ("data", "words"),
    [
        (png()[:40], "damaged"),
        (b"\x89PNG\r\n\x1a\n" + b"rubbish" * 50, "damaged"),
        (png(claim=(60_000, 60_000)), "too big"),  # A small file that would fill the memory.
    ],
)
def test_bad_pictures_give_a_clear_answer(data: bytes, words: str) -> None:
    with pytest.raises(PCControlError, match=words):
        worker.run_job({"job": "read"}, data)


def test_the_helper_can_be_stopped_and_ends_in_time() -> None:
    begun = time.monotonic()
    with pytest.raises(PCControlError, match="too long"):
        worker.run_job({"job": "read"}, png(), timeout_s=0.1)
    with pytest.raises(CancelledError):
        worker.run_job({"job": "read"}, png(), is_cancelled=lambda: True)
    assert time.monotonic() - begun < 5
    assert worker.run_job({"job": "read"}, png(100, 100))  # And the next job works.


def test_no_helper_without_free_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        worker.psutil, "virtual_memory", lambda: type("Memory", (), {"available": 10**8})()
    )
    monkeypatch.setattr(worker.subprocess, "Popen", lambda *a, **k: pytest.fail("It started."))
    with pytest.raises(PCControlError, match="too little free memory"):
        worker.run_job({"job": "read"}, png())


def _script(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    monkeypatch.setattr(worker, "_program", lambda: [sys.executable, "-c", code])


@pytest.mark.parametrize(
    ("code", "words"),
    [
        ("", "too much memory"),
        ("print('no json')", "can't open"),
        ("print('[1]')", "can't open"),
        ('print(\'{"problem": "PRIVATE"}\')', "can't open"),
        ('print(\'{"problem": "locked"}\')', "password"),
    ],
)
def test_strange_answers_of_the_helper(
    monkeypatch: pytest.MonkeyPatch, code: str, words: str
) -> None:
    _script(monkeypatch, code)
    with pytest.raises(PCControlError, match=words) as caught:
        worker.run_job({"job": "read"}, png())
    assert "PRIVATE" not in str(caught.value)


def test_a_press_without_an_answer_is_not_called_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _script(monkeypatch, "import time\nprint('{\"started\": 1}', flush=True)\ntime.sleep(60)")
    with pytest.raises(UncertainError):
        worker.run_job({"job": "press"}, timeout_s=2)


# Text recognition


def test_reading_order_of_columns_and_tables() -> None:
    def line(text: str, x: int, y: int, wide: int = 200) -> Line:
        return Line(text, (x, y, x + wide, y + 20))

    story = "a long line of a story that goes on"
    left = [line(f"left {n} {story}", 0, 30 * n) for n in range(4)]
    right = [line(f"right {n} {story}", 400, 30 * n + 4) for n in range(4)]
    mixed = [each for pair in zip(right, left, strict=True) for each in pair]
    assert in_order(mixed) == left + right
    names = [line(f"name {n}", 0, 30 * n, 80) for n in range(4)]
    values = [line(f"value {n}", 400, 30 * n, 80) for n in range(4)]
    rows = [each for pair in zip(names, values, strict=True) for each in pair]
    assert in_order(values + names) == rows


def test_certainty_is_told_without_an_invented_number() -> None:
    def reading(high: int, sure: float | None) -> Reading:
        return Reading((Line("abc", (0, 0, 50, high), sure),))

    assert "no number" in reading(20, None).certainty
    assert "very small" in reading(6, None).certainty
    assert reading(20, 0.81).certainty.startswith("81%")
    assert Reading().certainty == "no text found"


def test_damaged_answers_are_not_taken_for_text() -> None:
    for answer in ({"lines": [{"text": "x", "box": [1]}], "width": 1, "height": 1}, {}):
        with pytest.raises(PCControlError):
            to_reading(answer, "x")
    odd = to_reading(_answer("a\x1b[31mb\0c   d"), "x")
    assert odd.text == "a[31mbc d"


FAKE_TESSERACT = r"""
import sys
if "--list-langs" in sys.argv:
    print("List of available languages (2):\neng\nhin")
elif not sys.stdin.buffer.read().startswith(b"\xff\xd8\xff"):
    sys.exit(1)
else:
    head = "level page_num block_num par_num line_num word_num left top width height conf text"
    rows = [
        "1 1 0 0 0 0 0 0 800 600 -1 ", "5 1 1 1 1 1 10 10 90 30 92 फ़ाइल",
        "5 1 1 1 1 2 110 10 90 30 88 नहीं", "5 1 1 1 1 3 210 10 90 30 90 मिली",
    ]
    text = "\n".join("\t".join(row.split(" ")) for row in [head, *rows])
    sys.stdout.buffer.write(text.encode())
"""


def test_hindi_is_read_if_tesseract_is_there(tmp_path: Path) -> None:
    program = tmp_path / "fake.py"
    program.write_text(FAKE_TESSERACT, encoding="utf-8")
    hindi = TesseractReader([sys.executable, str(program)])
    assert hindi.problem() is None
    reading = BestReader(WindowsReader(), hindi).read(png(80, 60))
    assert reading.text == "फ़ाइल नहीं मिली"
    assert reading.reader == "Tesseract"
    assert reading.confidence == pytest.approx(0.9, abs=0.02)
    assert (reading.width, reading.height) == (800, 600)


def test_a_slow_tesseract_is_waited_for(tmp_path: Path) -> None:
    program = tmp_path / "fake.py"
    program.write_text("import time; time.sleep(0.5)\n" + FAKE_TESSERACT, encoding="utf-8")
    jpeg = {"jpeg": {"jpeg": base64.b64encode(b"\xff\xd8\xff" + b"x" * 300_000).decode()}}
    hindi = TesseractReader([sys.executable, str(program)], FakeWorker(jpeg))
    assert hindi.read(png()).text == "फ़ाइल नहीं मिली"


def test_a_window_that_hangs_does_not_stop_sam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture, "PAINT_S", 0.1)
    go_on = threading.Event()
    monkeypatch.setattr(capture, "_window_picture", lambda handle: go_on.wait(10))
    with pytest.raises(PCControlError, match="does not respond"):
        capture.window_picture(0)
    go_on.set()


def test_folder_windows_are_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explorer starts nearly every program, so it is also above SAM."""

    class Above:
        def __init__(self, pid: int, name: str) -> None:
            self.pid, self._name = pid, name

        def name(self) -> str:
            return self._name

    above = [Above(11, "cmd.exe"), Above(22, "Explorer.EXE"), Above(33, "userinit.exe")]
    monkeypatch.setattr(capture.psutil.Process, "parents", lambda self: above)
    pids, _ = capture._own()
    assert pids == {os.getpid(), 11}


def test_a_scan_with_more_pages_says_so(desk: Desk) -> None:
    path = desk.work / "scan.tiff"
    path.write_bytes(b"II*\0" + b"x" * 50)
    answer = _answer("First page here") | {"pages": 3}
    desk.pc.eyes.reader = WindowsReader(FakeWorker({"read": answer}))
    assert "3 pages, and I read only the first" in desk.do("documents.read", path=str(path)).message


def test_dark_letters_on_nothing_are_found() -> None:
    """A see-through background must not turn black, or the letters are lost."""
    done = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-Command", _DRAW],  # noqa: S607
        capture_output=True, check=True,
    )
    for wanted in done.stdout.decode().split():
        found = WindowsReader().read(base64.b64decode(wanted))
        assert found.text.startswith("Invoice")


_DRAW = """
Add-Type -AssemblyName System.Drawing
foreach ($colour in 'Black', 'White') {
  $picture = New-Object Drawing.Bitmap 700, 160, 'Format32bppArgb'
  $paint = [Drawing.Graphics]::FromImage($picture)
  $paint.Clear([Drawing.Color]::Transparent)
  $paint.TextRenderingHint = 'AntiAliasGridFit'
  $font = New-Object Drawing.Font 'Arial', 34
  $paint.DrawString('Invoice number 4711', $font, [Drawing.Brushes]::$colour, 20, 40)
  $out = New-Object IO.MemoryStream
  $picture.Save($out, [Drawing.Imaging.ImageFormat]::Png)
  [Convert]::ToBase64String($out.ToArray())
}
"""


def test_without_tesseract_sam_says_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TesseractReader, "_program", lambda self: [])
    hindi = TesseractReader()
    assert "not installed" in str(hindi.problem())
    reader = BestReader(WindowsReader(FakeWorker({"read": _answer("Hello")})), hindi)
    assert reader.read(png()).text == "Hello"


def test_a_failing_second_reader_does_not_lose_the_first() -> None:
    class Broken:
        name = "broken"

        def problem(self) -> None:
            return None

        def read(self, data: bytes, **_: Any) -> Reading:
            raise PCControlError("It broke.")

    reader = BestReader(WindowsReader(FakeWorker({"read": _answer("Hello")})), Broken())
    assert reader.read(png()).text == "Hello"


def test_what_counts_as_hindi() -> None:
    assert is_hindi("फ़ाइल नहीं मिली")
    assert is_hindi("Error: फ़ाइल नहीं मिली")
    assert not is_hindi("File not found")
    assert not is_hindi("123 !")


# One look at a window


def test_seeing_is_off_by_default(desk: Desk) -> None:
    desk.policy = Policy()
    with pytest.raises(NotAllowedError):
        desk.plan("screen.read")
    desk.allow(enabled=True, permissions=frozenset(set(AREAS) - {"screen"}))
    for action in ("screen.read", "screen.windows", "screen.copied", "screen.parts"):
        with pytest.raises(NotAllowedError, match="screen"):
            desk.plan(action)


def test_one_look_reads_the_window_and_keeps_nothing(
    desk: Desk, window: TextWindow, tmp_path: Path
) -> None:
    signs: list[tuple[str, bool]] = []
    desk.pc.eyes._on_sight = lambda what, on: signs.append((what, on))
    result = desk.do("screen.read")
    assert result.status is Status.DONE, result.message
    assert "Setup failed with error" in result.data["text"]
    assert "hidden-word" not in result.data["text"]
    assert signs == [("the window of installer", True), ("the window of installer", False)]
    look = desk.pc.eyes.last
    assert look is not None
    assert look.troubles[0].code == "0x80070005"
    # Neither the text nor the title is in the log, and no picture is on the disk.
    assert "Setup failed" not in desk.log
    assert window.title not in desk.log
    files = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    assert files <= {"audit.jsonl", "audit.lock"}


def test_a_window_that_is_covered_or_gone(desk: Desk, window: TextWindow) -> None:
    with pytest.raises(PCControlError, match="no window called"):
        desk.plan("screen.read", window="something else")
    with pytest.raises(PCControlError, match="gone"):
        capture.window_picture(1)


def test_the_picture_is_read_even_if_the_parts_are_not(
    desk: Desk, window: TextWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = desk.pc.eyes.job

    def job(what: Any, *args: Any, **more: Any) -> Any:
        if what["job"] == "elements":
            raise PCControlError("no parts")
        return real(what, *args, **more)

    monkeypatch.setattr(desk.pc.eyes, "job", job)
    assert "Setup failed" in desk.do("screen.read").data["text"]


def test_hindi_from_the_program_itself(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    with TextWindow(text="फ़ाइल नहीं मिली") as shown:
        found = [capture.Window(shown.handle, os.getpid(), "t", "C:\\x\\app.exe")]
        monkeypatch.setattr(capture, "visible_windows", lambda: found)
        data = desk.do("screen.read").data
    assert "फ़ाइल नहीं मिली" in data["text"]
    assert data["reader"] == "the program itself"
    assert "hidden-word" not in data["text"]


def test_a_window_that_hides_itself(desk: Desk, window: TextWindow) -> None:
    black = from_pixels(bytes(400 * 300 * 4), 400, 300)
    desk.pc.eyes.reader = WindowsReader(FakeWorker({"read": _answer()}))
    desk.pc.eyes.job = FakeWorker({"elements": {"elements": []}})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(capture, "window_picture", lambda handle: black)
        result = desk.do("screen.read")
    assert result.status is Status.FAILED
    assert "does not let" in result.message


def test_the_whole_screen_only_if_asked(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    taken: list[str] = []
    monkeypatch.setattr(
        capture, "screen_picture", lambda: taken.append("all") or from_pixels(b"\xff" * 400, 10, 10)
    )
    desk.pc.eyes.reader = WindowsReader(FakeWorker({"read": _answer("Hello")}))
    proposal = desk.plan("screen.read", window="screen")
    assert not taken  # Planning looks at nothing.
    assert desk.engine.run(proposal).data["source"] == "the whole screen"
    assert taken == ["all"]


def test_sam_does_not_list_her_own_windows() -> None:
    with TextWindow(title="SAM own window") as shown:
        assert shown.handle not in [w.handle for w in capture.visible_windows()]


def test_passwords_on_the_screen_are_hidden(desk: Desk) -> None:
    look = Look("x", Reading((Line("password: hunter2-secret", (0, 0, 9, 9)),)))
    assert "hunter2" not in look.text
    assert "hunter2" not in str(look.to_data())


def test_a_copied_picture(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    dib = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 32, 0, 16, 0, 0, 0, 0) + b"\xff" * 16
    monkeypatch.setattr(capture, "copied_picture", lambda: from_clipboard_format(dib))
    assert desk.do("screen.copied").status is Status.DONE
    assert worker.run_job({"job": "read"}, from_clipboard_format(dib).data)[0]["width"] == 2


# What SAM keeps


def test_a_picture_is_forgotten_by_itself_and_on_request() -> None:
    eyes = Eyes(keep_s=0.2)
    first, second = Look("1", Reading()), Look("2", Reading())
    eyes.remember(first)
    eyes.remember(second)
    assert eyes.last is second
    end = time.monotonic() + 5
    while eyes.last is not None and time.monotonic() < end:
        time.sleep(0.02)
    assert eyes.last is None
    assert eyes.forget() is False
    eyes = Eyes(keep_s=60)
    eyes.remember(first)
    assert eyes.forget() is True
    assert eyes.last is None
    waiting = [t for t in threading.enumerate() if getattr(t, "function", None) == eyes._expire]
    for timer in waiting:  # A stopped timer ends at once and lets the picture go.
        timer.join(2)
        assert not timer.is_alive()


def test_closing_pc_control_forgets_the_picture(desk: Desk) -> None:
    desk.pc.eyes.remember(Look("1", Reading()))
    desk.pc.close()
    assert desk.pc.eyes.last is None


# Documents


def test_a_pdf_is_read_page_by_page(desk: Desk) -> None:
    path = desk.file("a.pdf", pdf("First page here", "Second page here", "Third page here"))
    data = desk.do("documents.read", path=str(path)).data
    for words in ("[Page 1]", "First page here", "[Page 3]", "Third page here"):
        assert words in data["text"]
    assert data["pages"] == 3
    one = desk.do("documents.read", path=str(path), pages="2").data
    assert one["text"] == "Second page here"
    assert one["pages_read"] == [2, 2]
    result = desk.do("documents.read", path=str(path), pages="9")
    assert (result.status, "only 3 pages" in result.message) == (Status.FAILED, True)


@pytest.mark.parametrize("pages", ["0", "3-1", "1-30", "x", "-2", "1,2"])
def test_wrong_page_numbers(desk: Desk, pages: str) -> None:
    path = desk.file("a.pdf", pdf("x"))
    with pytest.raises(PCControlError, match="Pages must look like"):
        desk.plan("documents.read", path=str(path), pages=pages)


@pytest.mark.parametrize(
    ("name", "content", "words"),
    [
        ("a.pdf", b"not a pdf", "not a PDF"),
        ("a.pdf", b"%PDF-1.4\nbroken", "damaged"),
        ("a.png", b"", "empty"),
        ("a.png", b"MZ a program", "not a picture"),
        ("a.docx", b"PK\3\4 broken", ""),
        ("a.exe", b"MZ\x90\0\3\0\0\0\xff\xff", ""),
    ],
)
def test_damaged_and_wrong_files(desk: Desk, name: str, content: bytes, words: str) -> None:
    path = desk.file(name, content)
    result = desk.do("documents.read", path=str(path))
    assert result.status is Status.FAILED
    assert words in result.message
    assert desk.pc.eyes.last is None


def test_office_and_text_files_use_the_reader_of_v9(desk: Desk) -> None:
    path = desk.work / "a.docx"
    assert desk.do("documents.create", path=str(path), text="# Plan\nHello दुनिया.").ok
    data = desk.do("documents.read", path=str(path)).data
    assert "Hello दुनिया." in data["text"]
    assert data["reader"] == "the file itself"
    assert desk.do("documents.read", path=str(desk.file("a.txt", "plain"))).data["text"] == "plain"


def test_documents_keep_the_folder_rules(desk: Desk, tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(png())
    for path in (outside, desk.file("closed/a.png", png()), desk.file(".env", "x")):
        with pytest.raises(PCControlError):
            desk.plan("documents.read", path=str(path))
    assert desk.plan("documents.read", path=str(desk.file("a.png", png()))).plan.risk is Risk.READ
