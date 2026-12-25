"""Pictures, PDFs, and a small window of our own, so that no test looks at the real screen."""

from __future__ import annotations

import ctypes
import struct
import threading
import time
import zlib
from collections.abc import Mapping, Sequence
from ctypes import wintypes
from typing import Any

SECRET = "PRIVATE_SCREEN_WORDS"


def png(width: int = 4, height: int = 4, *, claim: tuple[int, int] | None = None) -> bytes:
    """A white picture. `claim` writes another size into the header, as an attacker would."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(
            ">I", zlib.crc32(kind + data)
        )  # fmt: skip

    size = struct.pack(">II", *(claim or (width, height)))
    rows = b"".join(b"\0" + b"\xff" * 3 * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", size + b"\x08\x02\0\0\0")
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def pdf(*pages: str) -> bytes:
    """A small, correct PDF with one line of text on each page."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    parts = [
        "<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Count {len(pages)}/Kids[{kids}]>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    for i, text in enumerate(pages):
        drawn = f"BT /F1 24 Tf 60 700 Td ({text}) Tj ET"
        parts += [
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents {5 + 2 * i} 0 R"
            "/Resources<</Font<</F1 3 0 R>>>>>>",
            f"<</Length {len(drawn)}>>stream\n{drawn}\nendstream",
        ]
    out, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(out))
        out += f"{number} 0 obj{part}endobj\n".encode()
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    end = f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n{table}"
    end += f"trailer<</Size {len(parts) + 1}/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF"
    return out + end.encode()


class TextWindow:
    """A real window with a text, a button, a field, and a password field."""

    def __init__(self, title: str = "SAM test window", text: str = "Setup failed") -> None:
        self.title, self.text = title, text
        self.presses = 0
        self.handle = 0
        self.field = 0
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> TextWindow:
        self._thread.start()
        assert self._ready.wait(10)
        time.sleep(0.4)  # The parts paint themselves a moment later.
        return self

    def __exit__(self, *_: object) -> None:
        ctypes.windll.user32.PostMessageW(wintypes.HWND(self.handle), 0x0010, 0, 0)
        self._thread.join(10)

    def field_text(self) -> str:
        out = ctypes.create_unicode_buffer(200)
        user = ctypes.windll.user32
        user.SendMessageW(wintypes.HWND(self.field), 0x000D, 200, out)
        return out.value

    def _run(self) -> None:
        user = ctypes.WinDLL("user32")
        proc = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )
        user.DefWindowProcW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        )  # fmt: skip
        user.DefWindowProcW.restype = ctypes.c_ssize_t
        user.CreateWindowExW.restype = wintypes.HWND
        user.CreateWindowExW.argtypes = (
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
            wintypes.HINSTANCE, wintypes.LPVOID,
        )  # fmt: skip

        def handle(window: int, message: int, w: int, low: int) -> int:
            if message == 0x0111 and w & 0xFFFF == 7:
                self.presses += 1
                return 0
            if message == 0x0002:
                user.PostQuitMessage(0)
                return 0
            return int(user.DefWindowProcW(window, message, w, low))

        class Class(ctypes.Structure):
            _fields_ = (
                ("style", wintypes.UINT), ("proc", proc), ("a", ctypes.c_int), ("b", ctypes.c_int),
                ("instance", wintypes.HINSTANCE), ("icon", wintypes.HANDLE),
                ("cursor", wintypes.HANDLE), ("brush", wintypes.HANDLE),
                ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR),
            )  # fmt: skip

        kept, name = proc(handle), f"SamTest{id(self)}"
        made = Class(0, kept, 0, 0, None, None, None, 6, None, name)
        user.RegisterClassW(ctypes.byref(made))
        child, border = 0x50000000, 0x00800000
        # Not activated, so that a test does not take the keyboard from the user.
        self.handle = user.CreateWindowExW(
            0x08000000, name, self.title, 0x00CF0000, 40, 40, 520, 260, None, None, None, None
        )
        parts: Sequence[tuple[str, str, int, tuple[int, int, int, int], int]] = (
            ("STATIC", self.text, 0, (20, 15, 460, 25), 0),
            ("BUTTON", "Try again", 0, (20, 60, 130, 32), 7),
            ("BUTTON", "Pay now", 0, (170, 60, 130, 32), 8),
            ("EDIT", "", border, (20, 110, 300, 26), 9),
            ("EDIT", "hidden-word", border | 0x20, (20, 150, 300, 26), 10),
        )
        for kind, text, style, (x, y, wide, high), number in parts:
            made_child = user.CreateWindowExW(
                0, kind, text, child | style, x, y, wide, high, self.handle, number, None, None
            )
            if number == 9:
                self.field = made_child
        user.ShowWindow(wintypes.HWND(self.handle), 4)
        user.UpdateWindow(wintypes.HWND(self.handle))
        self._ready.set()
        message = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user.TranslateMessage(ctypes.byref(message))
            user.DispatchMessageW(ctypes.byref(message))
        user.UnregisterClassW(name, None)


class FakeWorker:
    """Answers jobs from a table and remembers what it was asked. Starts no program."""

    def __init__(self, answers: Mapping[str, Any] | None = None) -> None:
        self.answers = dict(answers or {})
        self.jobs: list[dict[str, Any]] = []

    def __call__(self, job: Mapping[str, Any], data: bytes = b"", **_: Any) -> list[dict[str, Any]]:
        self.jobs.append(dict(job))
        answer = self.answers[job["job"]]
        if callable(answer):
            answer = answer(job)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, list) else [answer]
