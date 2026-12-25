"""What SAM can do with her eyes, as actions of PC control: same permissions, same yes, same log."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sam.pc_control.errors import CancelledError, NotAllowedError, PCControlError
from sam.pc_control.files import file, read_text, stamp
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.ooxml import DOCUMENT_TYPES
from sam.vision import capture
from sam.vision.camera import CameraShot, list_cameras, pick_camera
from sam.vision.elements import (
    MAX_ELEMENTS,
    Element,
    as_data,
    check_program,
    is_sensitive,
    pick,
    summary,
    to_elements,
    told,
)
from sam.vision.eyes import Eyes, Look
from sam.vision.pictures import MAX_BYTES, PICTURE_TYPES, Picture, checked
from sam.vision.reading import Line, Reading, is_hindi, joined, to_reading

WHOLE_SCREEN = "screen"
MAX_PAGES = 20
_PAGE_SIDE = 2_200
_WINDOW = "optional: part of a window's name. Without it: the front window"


class _Look(Action):
    permission = "screen"

    def __init__(self, eyes: Eyes) -> None:
        self.eyes = eyes

    def window(self, params: Mapping[str, str]) -> capture.Window:
        """The window that is meant. SAM's own windows are never among them."""
        return self.windows(params)[0]

    @staticmethod
    def windows(params: Mapping[str, str]) -> list[capture.Window]:
        found = capture.visible_windows()
        wanted = params.get("window", "").casefold().strip()
        if wanted:
            found = [w for w in found if wanted in f"{w.program}\n{w.title}".casefold()]
        if not found:
            raise PCControlError(
                f"I see no window called '{wanted[:60]}'." if wanted else "I see no open window.",
                log="there is no such window",
            )
        return found

    def elements(self, window: int, ctx: Context) -> tuple[Element, ...]:
        job = {"job": "elements", "window": window, "limit": MAX_ELEMENTS}
        return to_elements(self.eyes.job(job, is_cancelled=ctx.is_cancelled)[0])

    def read(self, picture: Picture, ctx: Context) -> Reading:
        return self.eyes.reader.read(picture.data, is_cancelled=ctx.is_cancelled)

    def keep(self, look: Look) -> Done:
        self.eyes.remember(look)
        count = len(look.reading.lines)
        return Done(f"I looked at {look.source} once and found {count} lines of text.",
                    look.to_data())  # fmt: skip


class ListWindows(_Look):
    id = "screen.windows"
    about = "the open windows, the front one first"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the open windows", "the screen")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        data = [{"program": w.program, "title": w.title} for w in capture.visible_windows()]
        names = ", ".join(dict.fromkeys(str(w["program"]) for w in data))
        return Done(f"Open windows: {names or 'none'}.", data)


class ReadScreen(_Look):
    id = "screen.read"
    about = "take one picture of a window or the whole screen, and read the text in it"
    params = {"window": f"{_WINDOW}; 'screen' means everything"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        whole = params.get("window", "").casefold().strip() == WHOLE_SCREEN
        if whole:
            return self.plan(params, "Take one picture and read it", "the whole screen")
        window = self.window(params)
        return self.plan(params, "Take one picture and read it", _of(window),
                         state=[window.handle, window.pid])  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        elements: tuple[Element, ...] = ()
        if plan.target == "the whole screen":
            with self.eyes.looking(plan.target):
                picture = capture.screen_picture()
            reading = self.read(picture, ctx)
        else:
            handle = plan.state[0]
            with (
                self.eyes.looking(plan.target),
                ThreadPoolExecutor(1, "sam-vision-parts") as pool,
            ):
                picture = capture.window_picture(handle)
                asked = pool.submit(self.elements, handle, ctx)
                reading = self.read(picture, ctx)
                try:
                    elements = asked.result()
                except CancelledError:
                    raise
                except PCControlError:  # Many games have no parts. The picture is enough.
                    elements = ()
            reading = _better(reading, elements)
        if not reading.lines and _is_black(picture):
            raise PCControlError("The window does not let programs take pictures of it.")
        return self.keep(Look(plan.target, reading, picture, elements))


def _of(window: capture.Window) -> str:
    return f"the window of {window.program}"


def _is_black(picture: Picture) -> bool:
    return not any(any(picture.data[54 + colour :: 4 * 997]) for colour in range(3))


def _better(reading: Reading, elements: tuple[Element, ...]) -> Reading:
    """Hindi that the picture reader does not know, but that the program itself reports."""
    lines = tuple(
        Line(e.name, e.box, 1.0) for e in elements if e.name and not e.password
    )  # fmt: skip
    if is_hindi("".join(line.text for line in lines)) and not is_hindi(reading.text):
        return Reading(lines, reading.width, reading.height, "the program itself", "hi")
    return reading


class ReadCopied(_Look):
    id = "screen.copied"
    about = "read the picture that you copied, for example with Windows + Shift + S"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Read the copied picture", "the copied picture")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        with self.eyes.looking(plan.target):
            picture = capture.copied_picture()
        return self.keep(Look(plan.target, self.read(picture, ctx), picture))


class WindowParts(_Look):
    id = "screen.parts"
    about = "the buttons, menus, and fields of a window, as its program reports them"
    params = {"window": _WINDOW}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        window = self.window(params)
        return self.plan(params, "Look at the parts of a window", _of(window),
                         state=[window.handle, window.pid])  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        with self.eyes.looking(plan.target):
            elements = self.elements(plan.state[0], ctx)
        kinds = summary(elements)
        if not kinds:
            return Done(f"{plan.target.capitalize()} reports no buttons or fields.", [])
        return Done(f"In {plan.target} there is: {told(kinds)}.", as_data(elements))


class _Touch(_Look):
    """Seeing a button is no permission to press it: this needs `input`, and a typed yes."""

    permission = "input"

    def find(self, ctx: Context, params: Mapping[str, str]) -> tuple[capture.Window, str]:
        if "screen" not in ctx.policy.permissions:
            raise NotAllowedError(
                "I don't have the 'screen' permission. You can give it with: sam pc allow screen"
            )
        found = self.windows(params)
        wanted = params.get("window", "").casefold().strip()
        if wanted and len(found) > 1:  # Never guess which one to touch.
            found = [w for w in found if w.title.casefold() == wanted]
            if len(found) != 1:
                raise PCControlError(
                    "More than one window fits. Please bring the right one to the front and leave "
                    "the name of the window out.",
                    log="more than one window fits",
                )
        return found[0], check_program(found[0].pid)

    def look(self, window: capture.Window, ctx: Context) -> tuple[Element, ...]:
        with self.eyes.looking(_of(window)):
            return self.elements(window.handle, ctx)


def _bound(window: capture.Window, element: Element, elements: tuple[Element, ...]) -> list[Any]:
    """What the yes belongs to. If the window asks something else by then, the yes is void."""
    kinds = ("dialog", "title")
    if is_sensitive(element.name):  # Else a running clock in the window would void every yes.
        kinds += ("text",)
    asks = "\n".join(e.name for e in elements if e.kind in kinds)
    seen = hashlib.sha256(f"{window.title}\n{asks}".encode("utf-8", "replace")).hexdigest()
    return [window.handle, window.pid, element.id, element.raw or element.name, seen]


def _in(window: capture.Window, program: str) -> str:
    return f"in {program}, window “{window.title[:80]}”" if window.title else f"in {program}"


class Press(_Touch):
    id = "screen.press"
    about = "press one button, link, or menu item in an app"
    params = {"name": "exactly what stands on it", "window": _WINDOW}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        window, program = self.find(ctx, params)
        elements = self.look(window, ctx)
        element = pick(elements, params["name"])
        warnings = ["I only know what is written on it, not what the app will do."]
        if is_sensitive(element.name):
            warnings.append(
                "This label often pays, deletes, sends, installs, or agrees to something. "
                "Please look at the window yourself before you say yes."
            )
        return self.plan(
            params, f"Press a {element.kind}", f"{program}", Risk.SENSITIVE,
            changes=(f"press “{element.name}” {_in(window, program)}",),
            state=_bound(window, element, elements),
            warnings=tuple(warnings),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        window, _, element, name, _ = plan.state
        job = {"job": "press", "window": window, "id": element, "name": name}
        self.eyes.job(job, is_cancelled=ctx.is_cancelled)
        return Done(f"I pressed “{' '.join(name.split())}”.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(None, "the app took it; what it did with it, only the window shows")


class Fill(_Touch):
    id = "screen.fill"
    about = "write text into one field of an app; never into a password field"
    params = {
        "field": "the name of the field", "text": "what to write", "window": _WINDOW,
    }  # fmt: skip

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        window, program = self.find(ctx, params)
        elements = self.look(window, ctx)
        element = pick(elements, params["field"], field_=True)
        if len(params["text"]) > 5_000:
            raise PCControlError("The text is too long.")
        return self.plan(
            params, "Write into a field", f"{program}", Risk.SENSITIVE,
            changes=(f"field “{element.name}” {_in(window, program)}",
                     f"new text: {params['text']}"),
            state=_bound(window, element, elements),
            warnings=("What stands in the field now is replaced.",),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        window, _, element, name, _ = plan.state
        job = {"job": "fill", "window": window, "id": element, "name": name,
               "text": plan.params["text"]}  # fmt: skip
        answers = self.eyes.job(job, is_cancelled=ctx.is_cancelled)
        matches = answers[-1].get("matches") is True
        return Done(f"I wrote into “{' '.join(name.split())}”.", {"matches": matches})

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(done.data["matches"], "the field was read again")


class ReadDocument(_Look):
    id = "documents.read"
    permission = "documents"
    about = "read a picture, PDF, Word, Excel, PowerPoint, or text file"
    params = {
        "path": "full path of the file",
        "pages": f"optional: pages of a PDF, such as 3 or 1-5; at most {MAX_PAGES} at once",
    }

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = file(ctx, params["path"])
        if path.stat().st_size > MAX_BYTES:
            raise PCControlError("The file is too big for me (over 60 MB).")
        if "pages" in params:
            _pages(params["pages"])
        return self.plan(params, "Read a document", str(path), state=stamp(path))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path = file(ctx, plan.params["path"])
        kind = path.suffix.lower()
        if kind == ".pdf":
            first, last = _pages(plan.params.get("pages", "1-10"))
            return self._pdf(ctx, path.read_bytes(), path.name, first, last)
        if kind in PICTURE_TYPES:
            picture = checked(path.read_bytes())
            done = self.keep(look := Look(path.name, self.read(picture, ctx), picture))
            if kind in (".tif", ".tiff") and look.reading.pages > 1:
                done.message += f" It has {look.reading.pages} pages, and I read only the first."
            return done
        text = read_text(path)
        reader = "the file itself" if kind in DOCUMENT_TYPES else "plain text"
        lines = tuple(Line(line, (0, 0, 0, 0), 1.0) for line in text.splitlines() if line.strip())
        return self.keep(Look(path.name, Reading(lines, reader=reader)))

    def _pdf(self, ctx: Context, data: bytes, name: str, first: int, last: int) -> Done:
        if b"%PDF-" not in data[:1024]:
            raise PCControlError("This is not a PDF file, whatever its name says.")
        job = {"job": "pdf", "first": first, "count": last - first + 1, "side": _PAGE_SIDE,
               "want": "text"}  # fmt: skip
        head, *found = self.eyes.job(job, data, timeout_s=120.0, is_cancelled=ctx.is_cancelled)
        total = int(head.get("pages", 0))
        if not found:
            raise PCControlError(f"The document has only {total} pages.")
        look = Look(name, joined([to_reading(page, "Windows") for page in found]))
        done = self.keep(look)
        done.data |= {"pages_read": [first, first + len(found) - 1], "pages": total}
        done.message = f"I read {len(found)} of {total} pages of {name}, as pictures."
        return done


def _pages(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{1,5})(?:\s*-\s*(\d{1,5}))?\s*", text)
    first = int(match[1]) if match else 0
    last = int(match[2] or first) if match else 0
    if not 1 <= first <= last or last - first >= MAX_PAGES:
        raise PCControlError(f"Pages must look like 3 or 1-5, at most {MAX_PAGES} at once.")
    return first, last


class ListCameras(_Look):
    id = "camera.list"
    permission = "camera"
    about = "the names of the cameras; none is turned on"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the cameras", "this computer")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        names = [camera.name for camera in list_cameras(self.eyes.job)]
        return Done(f"Cameras: {', '.join(names) or 'none'}.", names)


class TakePhoto(_Look):
    id = "camera.photo"
    permission = "camera"
    about = "turn the camera on, take one picture, and turn it off again"
    params = {"camera": "optional: part of the camera's name"}

    def __init__(self, eyes: Eyes) -> None:
        super().__init__(eyes)
        self.shot = CameraShot()

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        camera = pick_camera(list_cameras(self.eyes.job), params.get("camera", ""))
        return self.plan(
            params, "Take one picture with the camera", camera.name, Risk.SENSITIVE,
            changes=("the camera is on until the picture is taken, at most a minute",
                     "the picture stays in memory for five minutes and is not saved"),
            state=[camera.id], undo="say: forget the picture",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        camera = pick_camera(list_cameras(self.eyes.job), plan.params.get("camera", ""))
        if [camera.id] != plan.state:
            raise PCControlError("The camera has changed, so I did nothing.")
        picture = self.shot.take(
            camera,
            on_change=lambda on: self.eyes.show("the camera", on),
            is_cancelled=ctx.is_cancelled,
            wait=self.eyes.camera_wait,
        )
        look = self.eyes.remember(Look("the camera picture", self.read(picture, ctx), picture))
        text = f" I can read this in it: {look.text[:500]}" if look.text else ""
        return Done(f"I took one picture, and the camera is off again.{text}", look.to_data())

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(True, "the program that used the camera has ended")


ACTIONS = (ListWindows, ReadScreen, ReadCopied, WindowParts, Press, Fill, ReadDocument,
           ListCameras, TakePhoto)  # fmt: skip
