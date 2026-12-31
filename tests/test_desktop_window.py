"""V11.5 to V11.7: the real window and service on an empty workspace, with pretended models.

The window is mapped but transparent, so nothing appears on the screen of whoever runs this.
"""

from __future__ import annotations

import gc
import json
import re
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

import pytest

import sam.core.app as app_module
from conversation_fakes import FakeModel
from sam.core.app import SamApp
from sam.core.errors import SamError
from sam.desktop import install, update
from sam.desktop.pages import PAGES
from sam.desktop.pages.base import Page
from sam.desktop.service import SamService, for_window
from sam.desktop.theme import DARK, LIGHT, Colors, rgb
from sam.desktop.window import ControlCenter
from sam.pc_control.policy import Protected
from sam.settings import NeedsYesError
from sam.settings.catalog import CATALOG
from sam.settings.engine import get
from sam.voice.activation import ActivationController
from sam.voice.manager import VoiceManager
from sam.voice.standby import StandbySession, StandbySettings
from voice_fakes import (
    QUIET,
    SPEECH,
    WAKE,
    FakeDetector,
    FakeEngine,
    FakeSpeaker,
    ScriptedMicrophone,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The window needs Windows")
COMMAND = [QUIET, WAKE, *[QUIET] * 5, *[SPEECH] * 10]


@pytest.fixture()
def rig(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Pretended models, microphone, and speaker behind the real app."""
    chat = FakeModel("Hello ", name="fake")
    microphone = ScriptedMicrophone([*COMMAND, *[QUIET] * 5000])
    parts: dict[str, Any] = {"chat": chat, "mic": microphone, "sessions": []}
    create = app_module.create_engine

    def engine(*args: Any, **kwargs: Any) -> Any:
        made = create(*args, **kwargs)
        made.models = [chat]
        return made

    def voice(*_args: Any) -> VoiceManager:
        parts["voice"] = VoiceManager(
            stt=FakeEngine("ears"), tts=FakeEngine("mouth"), microphone=microphone,
            speaker=FakeSpeaker(), available_ram_mb=lambda: 9_000.0,
        )  # fmt: skip
        return parts["voice"]

    def standby(config: Any, _dir: Path, manager: VoiceManager, **hooks: Any) -> StandbySession:
        session = StandbySession(
            manager, FakeDetector(),
            ActivationController(cooldown_s=0, on_change=hooks["on_change"]),
            StandbySettings(speak=config["wake"]["speak_reply"]), reply=hooks["reply"],
            on_problem=hooks["on_problem"], guard=hooks["guard"],
        )  # fmt: skip
        parts["sessions"].append(session)
        return session

    monkeypatch.setattr(app_module, "create_engine", engine)
    monkeypatch.setattr(app_module, "create_voice_manager", voice)
    monkeypatch.setattr(app_module, "create_standby", standby)
    return parts


@pytest.fixture()
def service(temp_workspace: Path, rig: dict[str, Any]) -> Iterator[SamService]:
    made = SamService(temp_workspace)
    made.open()
    yield made
    made.close()


class Rig:
    """The window and a way to let it work for a while."""

    def __init__(self, root: Path) -> None:
        self.window = ControlCenter(root, hidden=True)
        self.window.tk.attributes("-alpha", 0.0)
        self.window.tk.deiconify()
        self.until(lambda: self.window.ready)

    def until(self, test: Callable[[], Any], seconds: float = 10.0) -> None:
        end = time.monotonic() + seconds
        while not test():
            assert time.monotonic() < end, "This did not happen in time"
            self.window.tk.update()
            time.sleep(0.005)

    def settle(self) -> None:
        """Let everything that was asked for finish."""
        done = threading.Event()
        for lane in ("work", "settings", "look", "models", "memory"):
            self.window.service.do(lane, lambda: None, lambda _r, _e: done.set())
            self.until(done.is_set)
            done.clear()

    def widgets(self, page: str, kind: type[Any]) -> list[Any]:
        found, look = [], [self.window.pages[page]]
        while look:
            children = look.pop().winfo_children()
            found += [c for c in children if isinstance(c, kind)]
            look += children
        return found

    def press(self, page: str, text: str) -> None:
        next(b for b in self.widgets(page, ttk.Button) if b.cget("text") == text).invoke()

    def saved(self) -> Any:
        path = self.window.service.app.paths.local_config_file
        return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture()
def desk(temp_workspace: Path, rig: dict[str, Any]) -> Iterator[Rig]:
    made = Rig(temp_workspace)
    yield made
    made.window.quit()


# Colors


@pytest.mark.parametrize("colors", [LIGHT, DARK])
def test_all_text_can_be_read(colors: Colors) -> None:
    """The contrast that WCAG AA asks for: 4.5 to 1."""

    def light(color: str) -> float:
        parts = [c / 255 for c in rgb(color)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    c = colors
    for text, back in (
        (c.text, c.page), (c.quiet, c.page), (c.text, c.field), (c.text, c.button),
        (c.text, c.button_over), (c.on_accent, c.accent), (c.danger, c.page),
        (c.danger, c.button), (c.side_text, c.side), ("#ffffff", c.side_chosen),
        ("#2b1a1f", c.live),
    ):  # fmt: skip
        dark, bright = sorted((light(text), light(back)))
        assert (bright + 0.05) / (dark + 0.05) >= 4.5, (text, back)


# The window


def test_every_page_opens_and_shows_real_values(desk: Rig) -> None:
    faults: list[Any] = []
    desk.window.tk.report_callback_exception = lambda *fault: faults.append(fault)
    for name in PAGES:
        desk.window.show(name)
        desk.settle()
        assert desk.window.shown == name
        if name != "chat":
            assert desk.widgets(name, ttk.Label)
    assert not faults
    shown = {path for page in desk.window.pages.values() for path in page.shows}
    drawn_otherwise = {"modes.personality_mode", "voice.tts.voice"}
    assert {s.path for s in CATALOG} - shown == drawn_otherwise


def test_opening_the_window_loads_no_model_and_no_microphone(
    desk: Rig, rig: dict[str, Any]
) -> None:
    desk.window.show("voice")
    desk.window.show("models")
    desk.settle()
    assert rig["mic"].opened == 0
    assert rig["voice"].stt.loads == rig["voice"].tts.loads == rig["chat"].prepared == 0


def test_a_switch_changes_the_real_settings_and_the_running_sam(desk: Rig) -> None:
    desk.window.show("personality")
    app = desk.window.service.app
    button = next(
        b for b in desk.widgets("personality", ttk.Radiobutton) if b.cget("text") == "Warm"
    )
    button.invoke()
    desk.until(lambda: app.config["personality"]["warmth"] == "warm")
    assert desk.saved()["personality"]["warmth"] == "warm"
    assert app.conversation is not None and app.conversation.settings.style["warmth"] == "warm"
    desk.press("personality", "Teacher")
    desk.until(lambda: app.config["modes"]["personality_mode"] == "teacher")
    assert app.conversation.settings.mode == "teacher"


def test_more_access_is_asked_and_a_no_changes_nothing(
    desk: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    answer = [False]

    def ask(_title: str, text: str, _yes: str, **_more: Any) -> bool:
        asked.append(text)
        return answer[0]

    monkeypatch.setattr(desk.window, "ask", ask)
    desk.window.show("permissions")
    desk.window.save({"pc.enabled": True})
    desk.until(lambda: asked)
    desk.settle()
    assert "PC permissions" in asked[0]
    assert desk.window.value("pc.enabled") is False
    answer[0] = True
    desk.window.save({"pc.enabled": True})
    desk.until(lambda: desk.window.value("pc.enabled"))
    desk.window.save({"pc.enabled": False})  # Less access: no question.
    desk.until(lambda: not desk.window.value("pc.enabled"))
    assert len(asked) == 2


def test_the_question_means_no_unless_yes_is_pressed(desk: Rig) -> None:
    window = desk.window

    def answer(press: str) -> None:
        box = next(w for w in window.tk.winfo_children() if isinstance(w, tk.Toplevel))
        if press == "escape":
            box.event_generate("<Escape>")
            box.destroy()
            return
        line = box.winfo_children()[0].winfo_children()[-1]
        next(b for b in line.winfo_children() if b.cget("text") == press).invoke()

    for press, expected in (("Cancel", False), ("Allow", True), ("escape", False)):
        window.tk.after(50, answer, press)
        assert window.ask("Please check", "SAM may do more.", "Allow") is expected


def test_chat_shows_the_answer_and_the_question(desk: Rig, rig: dict[str, Any]) -> None:
    rig["chat"].answers = [["Namaste, ", "main theek hoon."]]
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._input.insert("1.0", "Kaise ho?")
    page._press()
    desk.until(lambda: not desk.window.service.is_answering)
    desk.until(lambda: "main theek hoon." in page._text.get("1.0", "end"))
    text = page._text.get("1.0", "end")
    assert text.count("Namaste, main theek hoon.") == 1 and "Kaise ho?" in text
    assert page._send.cget("text") == "Send"


def test_an_answer_can_be_stopped(desk: Rig, rig: dict[str, Any]) -> None:
    rig["chat"].answers = [["One. ", "Two."]]
    rig["chat"].hold = threading.Event()
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._say("Count")
    desk.until(rig["chat"].waiting.is_set)
    page._press()
    desk.until(lambda: not desk.window.service.is_answering)
    desk.settle()
    assert "Two." not in page._text.get("1.0", "end")


def test_new_colors_keep_the_page_and_the_conversation(desk: Rig) -> None:
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._write("sam", "Do not lose this.")
    page._input.insert("1.0", "half a sent")
    was_dark = desk.window.theme.dark
    desk.window.save({"desktop.theme": "light" if was_dark else "dark"})
    desk.until(lambda: desk.window.theme.dark is not was_dark)
    page = desk.window.pages["chat"]
    assert "Do not lose this." in page._text.get("1.0", "end")
    assert page._input.get("1.0", "end").strip() == "half a sent"


def test_the_line_shows_while_the_microphone_is_on(desk: Rig, rig: dict[str, Any]) -> None:
    window = desk.window
    window.ask = lambda *_a, **_k: True  # type: ignore[method-assign]
    window.toggle_listening()  # Asks for the wake word first.
    desk.until(lambda: rig["mic"].is_recording)
    desk.until(window._live.winfo_ismapped)
    assert "microphone is on" in window._live.cget("text")
    assert window._listen.cget("text") == "Stop listening"
    window.toggle_listening()
    desk.until(lambda: not window.service.is_listening)
    desk.until(lambda: not window._live.winfo_ismapped())
    assert not rig["mic"].is_recording


def test_a_fault_in_a_page_does_not_end_the_window(desk: Rig) -> None:
    desk.window.tk.after(0, lambda: 1 / 0)
    desk.until(desk.window._bar.winfo_ismapped)
    assert "ZeroDivisionError" in desk.window._notice.cget("text")
    desk.window.show("voice")


def test_an_idle_window_paints_nothing(desk: Rig) -> None:
    """Once, each tick painted some buttons anew, which took 39 % of a processor core."""
    window = desk.window
    window.show("features")
    desk.settle()
    changed: list[Any] = []
    for part in (window._doing, window._listen, window._portrait, window._live):
        part.configure = lambda *a, **k: changed.append((a, k))  # type: ignore[method-assign]
    for _ in range(5):
        window._show_state()
        window.pages["features"].on_tick()
    for part in (window._doing, window._listen, window._portrait, window._live):
        del part.configure
    assert changed == []


def test_notes_leave_the_screen_with_the_page(desk: Rig) -> None:
    window = desk.window
    window.show("memory")
    desk.press("memory", "Set up the memory")
    desk.until(lambda: window.service.memory_state() == "ready")
    window.service.add_note("Likes masala chai")
    window.refresh()
    page = window.pages["memory"]
    desk.until(lambda: page._notes)
    row = page._tree.item(page._tree.get_children()[0], "values")
    assert row[1] == "Likes masala chai"
    window.show("home")
    assert not page._notes and not page._tree.get_children()


def test_closing_frees_everything_and_python_tidies_again(
    temp_workspace: Path, rig: dict[str, Any]
) -> None:
    before = {t.name for t in threading.enumerate()}
    desk = Rig(temp_workspace)
    assert not gc.isenabled()  # Only the thread of the window may free its parts.
    asked: list[Any] = []
    desk.window.ask = lambda *a, **_k: bool(asked.append(a))  # type: ignore[method-assign]
    desk.window.save({"voice.wake.enabled": True})
    desk.until(lambda: asked)  # Nobody is there to answer, so it must not wait for ever.
    desk.window.service.change({"voice.wake.enabled": True},
                               confirmed=_reasons(desk.window.service))  # fmt: skip
    desk.window.service.start_listening()
    desk.until(lambda: rig["mic"].is_recording)
    desk.window.quit()
    assert gc.isenabled()
    assert not rig["mic"].is_recording
    assert {t.name for t in threading.enumerate()} <= before
    assert not desk.window.service.app.running


def test_closing_can_leave_sam_by_the_clock(desk: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    class Tray:
        is_shown = True

        def __init__(self, *_args: Any) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr("sam.desktop.window.native.TrayIcon", Tray)
    window = desk.window
    window.save({"desktop.close_to_tray": True})
    desk.until(lambda: window._tray is not None)
    window.close_button()
    assert window.tk.state() == "withdrawn" and not window._closing
    window.service.tell("tray", "show")
    desk.until(lambda: window.tk.state() == "normal")
    tray = window._tray
    window.save({"desktop.close_to_tray": False})
    desk.until(lambda: window._tray is None)
    assert tray is not None and tray.closed  # type: ignore[attr-defined]


def test_after_crashes_nothing_starts_by_itself(
    temp_workspace: Path, rig: dict[str, Any]
) -> None:
    config = {"desktop": {"listen_on_start": True}, "voice": {"wake": {"enabled": True}}}
    (temp_workspace / "config" / "local_config.json").write_text(json.dumps(config))
    for safe in (True, False):
        window = ControlCenter(temp_workspace, hidden=True, safe=safe)
        end = time.monotonic() + (0.6 if safe else 10)
        while time.monotonic() < end and not rig["mic"].is_recording:
            window.tk.update()
            time.sleep(0.005)
        assert rig["mic"].is_recording is not safe
        window.quit()


# Every button


class Answers:
    """What a pretended user says in the dialogs."""

    def __init__(self) -> None:
        self.yes = False
        self.words: list[str] | None = None
        self.path = ""
        self.asked: list[str] = []


@pytest.fixture()
def user(desk: Rig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Answers:
    answers = Answers()

    def ask(title: str, _text: str, _yes: str, **_more: Any) -> bool:
        answers.asked.append(title)
        return answers.yes

    monkeypatch.setattr(desk.window, "ask", ask)
    monkeypatch.setattr(Page, "ask_text", lambda *_a, **_k: answers.words)
    for name in ("askdirectory", "asksaveasfilename", "askopenfilename"):
        monkeypatch.setattr(filedialog, name, lambda **_k: answers.path)
    monkeypatch.setattr(desk.window, "wait", lambda box: box.destroy())
    monkeypatch.setattr("os.startfile", lambda *_a: None)
    monkeypatch.setattr("webbrowser.open", lambda *_a: True)
    windows = tmp_path / "windows"
    windows.mkdir()
    monkeypatch.setattr(install, "known_folder", lambda _name: windows)
    monkeypatch.setattr(install, "_register", lambda _home: None)
    return answers


def _forbidden(*_args: Any, **_more: Any) -> Any:
    raise AssertionError("This needs the user's yes first")


@pytest.mark.parametrize("name", list(PAGES))
def test_every_button_is_safe_when_the_user_says_no(
    desk: Rig, user: Answers, rig: dict[str, Any], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(update, "look", _forbidden)
    monkeypatch.setattr(update, "download", _forbidden)
    faults: list[Any] = []
    monkeypatch.setattr(desk.window, "_fault", lambda *fault: faults.append(fault))
    desk.window.tk.report_callback_exception = desk.window._fault
    desk.window.show(name)
    desk.settle()
    before = desk.window.service.app.config
    for button in desk.widgets(name, ttk.Button):
        if button.winfo_exists() and button.cget("text") not in ("Open", "Send"):
            button.invoke()
            desk.settle()
    assert not faults
    after = desk.window.service.app.config
    assert after["pc"] == before["pc"] and after["memory"] == before["memory"]
    assert rig["mic"].opened == 0 and not desk.window._closing


def test_permissions_can_be_given_and_taken_back(
    desk: Rig, user: Answers, tmp_path: Path
) -> None:
    window = desk.window
    window.service.app._protected = Protected(closed=(Path("C:/Windows"),))
    window.show("permissions")
    desk.settle()
    user.yes, user.path = True, str(tmp_path)
    desk.press("permissions", "Allow reading")
    desk.until(lambda: window.value("pc.folders"))
    assert window.value("pc.folders")[0]["access"] == "read"
    user.words = ["wikipedia.org"]
    desk.press("permissions", "Add a website")
    desk.until(lambda: window.value("pc.sites"))
    desk.settle()
    line = window.pages["permissions"]._folders.winfo_children()[0]
    next(b for b in line.winfo_children() if isinstance(b, ttk.Button)).invoke()
    desk.until(lambda: not window.value("pc.folders"))
    assert window.value("pc.sites")
    desk.press("permissions", "Forbid everything")
    desk.until(lambda: not window.value("pc.sites"))


def test_notes_can_be_added_changed_saved_and_deleted(
    desk: Rig, user: Answers, tmp_path: Path
) -> None:
    window = desk.window
    window.show("memory")
    page = window.pages["memory"]
    desk.press("memory", "Set up the memory")
    desk.until(lambda: window.service.memory_state() == "ready")
    desk.settle()
    user.words = ["my password is hunter2"]
    desk.press("memory", "Add a note")
    desk.until(lambda: "keeps no passwords" in window._notice.cget("text"))
    user.words = ["Likes chai"]
    desk.press("memory", "Add a note")
    desk.until(lambda: page._notes)
    page._tree.selection_set(next(iter(page._notes)))
    user.words = ["Likes masala chai"]
    desk.press("memory", "Change it")
    desk.until(lambda: [n.payload.text for n in page._notes.values()] == ["Likes masala chai"])
    user.yes, user.path = True, str(tmp_path / "notes.json")
    desk.press("memory", "Save all as a file")
    desk.until(lambda: Path(user.path).is_file())
    assert "masala chai" in Path(user.path).read_text(encoding="utf-8")
    page._tree.selection_set(next(iter(page._notes)))
    desk.press("memory", "Delete it")
    desk.until(lambda: not page._notes)
    user.words = ["yes please"]
    desk.press("memory", "Delete the whole memory")
    desk.settle()
    assert window.service.memory_state() == "ready"
    user.words = ["WIPE SAM MEMORY"]
    desk.press("memory", "Delete the whole memory")
    desk.until(lambda: window.service.memory_state() == "not_set_up")


def test_settings_can_be_saved_loaded_and_reset(
    desk: Rig, user: Answers, tmp_path: Path
) -> None:
    window = desk.window
    window.save({"personality.warmth": "warm"})
    desk.until(lambda: window.value("personality.warmth") == "warm")
    window.show("system")
    user.yes, user.path = True, str(tmp_path / "settings.json")
    desk.press("system", "Save to a file")
    desk.until(lambda: Path(user.path).is_file())
    desk.press("system", "Reset everything")
    desk.until(lambda: window.value("personality.warmth") != "warm")
    desk.press("system", "Load from a file")
    desk.until(lambda: window.value("personality.warmth") == "warm")
    user.path = str(tmp_path / "report.txt")
    desk.press("system", "Make a report")
    desk.until(lambda: Path(user.path).is_file())
    desk.press("system", "Check SAM now")
    desk.until(lambda: window.pages["system"]._health.cget("text"))
    source = window.service.app.paths.root / "src" / "sam"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text('__version__ = "1.0.0"\n')
    desk.press("system", "Make the desktop and Start menu icons")
    desk.until(lambda: "on the desktop" in window._notice.cget("text"))


def test_an_update_needs_three_steps_and_starts_anew(
    desk: Rig, user: Answers, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    done: list[str] = []
    release = update.Release("9.9.9", 2**20, "0" * 64, "https://github.com/x", "https://y")
    monkeypatch.setattr(update, "look", lambda: done.append("look") or release)
    monkeypatch.setattr(update, "download", lambda *_a: done.append("download") or tmp_path)
    monkeypatch.setattr(update, "use_package", lambda *_a: done.append("use") or "9.9.9")
    monkeypatch.setattr(desk.window, "start_again", lambda: done.append("anew"))
    desk.window.show("system")
    page = desk.window.pages["system"]
    desk.settle()
    assert done == [] and page._get.instate(["disabled"])
    user.yes = True
    desk.press("system", "Check for updates")
    desk.until(lambda: page._get.instate(["!disabled"]))
    assert done == ["look"] and "9.9.9" in page._version.cget("text")
    desk.press("system", "Update now")
    desk.until(lambda: "anew" in done)
    assert done == ["look", "download", "use", "anew"]
    assert user.asked == ["Check for updates", "Update SAM"]


def test_a_mode_of_ones_own(desk: Rig, user: Answers) -> None:
    window = desk.window
    window.show("personality")
    user.words, user.yes = ["cricket fan", "Talks a lot about cricket."], True
    desk.press("personality", "Add a mode of your own")
    desk.until(lambda: window.value("companion.custom_modes"))
    assert "cricket" in str(window.value("companion.custom_modes"))


# The service, without a window


def _reasons(service: SamService) -> tuple[str, ...]:
    try:
        service.change({"voice.wake.enabled": True})
    except NeedsYesError as exc:
        return tuple(exc.reasons)
    return ()


def _allow(service: SamService, changes: dict[str, Any]) -> None:
    """Save it, and say yes to exactly what it asks."""
    try:
        service.change(changes)
    except NeedsYesError as exc:
        service.change(changes, confirmed=exc.reasons)


@pytest.fixture()
def papers(service: SamService, tmp_path: Path) -> Path:
    """A folder that may be allowed, although tests run in a protected place."""
    service.app._protected = Protected(closed=(Path("C:/Windows"), service.app.paths.root))
    folder = tmp_path / "papers"
    folder.mkdir()
    return folder


def _wait(test: Callable[[], Any], seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, "This did not happen in time"
        time.sleep(0.005)


def test_every_command_in_a_message_names_a_page() -> None:
    """A window has no terminal, so no message may send the user there."""
    source = Path(app_module.__file__).parents[1]
    commands: set[str] = set()
    for folder in ("conversation", "core", "voice", "avatar", "pc_control", "vision", "devices"):
        for path in (source / folder).glob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if "`sam " in line or line.lstrip().startswith("#"):
                    continue  # Written for developers.
                commands |= set(re.findall(
                    r"sam (?:memory|modules|voice|pc|avatar|chat|config|home|phone) "
                    r"[\w.-]+(?: [\w.\"-]+)?", line, re.ASCII
                ))  # fmt: skip
    assert len(commands) >= 20
    for command in commands:
        shown = for_window(f"You can do it with: {command} x")
        assert "sam " not in shown, command
        assert "page" in shown or "sam pc do" in command, command
    undo = for_window("You can undo this with: sam pc do files.undo id=20260101-1")
    assert undo == 'You can undo this in the chat by writing "undo that"'
    assert for_window("I am sam and I like you") == "I am sam and I like you"


def test_listening_goes_on_with_a_new_voice(service: SamService, rig: dict[str, Any]) -> None:
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    _wait(lambda: rig["mic"].is_recording)
    first = rig["sessions"][-1]
    service.change({"voice.tts.speed": 1.2})
    _wait(lambda: rig["mic"].is_recording and rig["sessions"][-1] is not first)
    assert len(rig["sessions"]) == 2
    service.change({"voice.wake.enabled": False})
    assert not service.is_listening and not rig["mic"].is_recording


def test_a_muted_microphone_stays_muted_after_a_change(
    service: SamService, rig: dict[str, Any]
) -> None:
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    _wait(lambda: rig["mic"].is_recording)
    service.toggle_mute()
    _wait(lambda: not rig["mic"].is_recording)
    service.change({"voice.tts.speed": 1.2})
    time.sleep(0.2)
    assert rig["sessions"][-1].muted and not rig["mic"].is_recording


def test_spoken_words_and_answers_reach_the_window(
    service: SamService, rig: dict[str, Any]
) -> None:
    rig["chat"].answers = ["Of course."]
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    seen: dict[str, str] = {}

    def look() -> bool:
        while not service.events.empty():
            event = service.events.get()
            seen[event.kind] = event.text
        return "said" in seen

    _wait(look)
    assert seen["heard"] and seen["said"] == "Of course."


def test_settings_changed_elsewhere_are_followed(service: SamService) -> None:
    assert service.reload_if_changed() is False
    path = service.app.paths.local_config_file
    service.change({"personality.warmth": "warm"})
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["personality"]["warmth"] = "reserved"
    time.sleep(0.02)
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert service.reload_if_changed() is True
    assert service.app.config["personality"]["warmth"] == "reserved"
    time.sleep(0.02)
    path.write_text("{ broken", encoding="utf-8")
    assert service.reload_if_changed() is False
    assert service.app.config["personality"]["warmth"] == "reserved"


def test_a_needed_module_cannot_be_switched_off(service: SamService) -> None:
    needed = next((m for m in service.modules() if m["needed_by"]), None)
    if needed is not None:
        with pytest.raises(SamError, match="needed by"):
            service.switch_module(needed["module_id"], False)
    service.switch_module("avatar", False)
    assert not next(m for m in service.modules() if m["module_id"] == "avatar")["enabled"]
    service.switch_module("avatar", True)
    assert service.app.registry.get("avatar").enabled


def test_protected_folders_cannot_be_allowed(
    service: SamService, papers: Path, tmp_path: Path
) -> None:
    for folder in (str(Path.home()), str(service.app.paths.root), "C:\\", str(tmp_path / "no")):
        with pytest.raises(SamError):
            service.with_folder(folder, "read")
    change = service.with_folder(str(papers), "read")
    with pytest.raises(NeedsYesError, match="read files in"):
        service.change(change)
    with pytest.raises(SamError):
        service.with_folder(str(papers), "everything")


def test_forbidding_everything_needs_no_question(service: SamService, papers: Path) -> None:
    wanted = {"pc.enabled": True, "pc.permissions.files": True} | service.with_folder(
        str(papers), "write"
    )
    with pytest.raises(NeedsYesError) as asked:
        service.change(wanted)
    service.change(wanted, confirmed=asked.value.reasons)
    assert service.app.pc_policy().folders
    service.forbid_everything()
    policy = service.app.pc_policy()
    assert not policy.enabled and not policy.folders and "files" not in policy.permissions


def test_one_wake_word_must_stay(service: SamService) -> None:
    on = [p["name"] for p in service.wake_phrases() if p["enabled"]]
    assert "sam" in on
    for name in on[1:]:
        service.set_wake_phrase(name, False)
    with pytest.raises(SamError, match="At least one"):
        service.set_wake_phrase(on[0], False)
    assert [p["name"] for p in service.wake_phrases() if p["enabled"]] == on[:1]


def test_notes_need_the_users_steps(service: SamService) -> None:
    assert service.memory_state() == "not_set_up"
    service.set_up_memory()
    assert service.memory_state() == "ready"
    service.add_note("Likes chai")
    with pytest.raises(SamError):
        service.add_note("My password is hunter2secret")
    notes, unreadable = service.notes()
    assert [n.payload.text for n in notes] == ["Likes chai"] and unreadable == 0
    service.edit_note(notes[0], "Likes masala chai")
    changed = service.notes()[0][0]
    assert changed.payload.text == "Likes masala chai"
    with pytest.raises(SamError):
        service.delete_all_notes("yes")  # Only the exact words count.
    assert service.notes()[0]
    service.delete_note(changed.memory_id)
    assert service.notes()[0] == []
    service.change({"memory.incognito": True})
    assert service.memory_state() == "incognito"
    with pytest.raises(SamError):
        service.notes()


def test_low_memory_frees_models_only_if_wanted(
    service: SamService, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(service.models, "relieve", lambda: calls.append("x") or ["gemma"])
    monkeypatch.setattr(
        "sam.desktop.service.psutil.virtual_memory",
        lambda: type("Memory", (), {"available": 100 * 2**20})(),
    )
    service.look_after_memory()
    assert not calls  # Not asked more often than every half minute.
    service._memory_checked = -1000.0
    service.look_after_memory()
    _wait(lambda: calls)
    service.change({"desktop.free_memory_when_low": False})
    service._memory_checked = -1000.0
    service.look_after_memory()
    assert len(calls) == 1


def test_a_bad_job_does_not_end_its_lane(service: SamService) -> None:
    results: list[Any] = []
    service.do("work", lambda: 1 / 0, lambda r, e: results.append((r, type(e))))
    service.do("work", lambda: 7, lambda r, e: results.append((r, type(e))))
    _wait(lambda: _run_done(service) or len(results) == 2)
    assert results == [(None, ZeroDivisionError), (7, type(None))]


def _run_done(service: SamService) -> bool:
    while not service.events.empty():
        event = service.events.get()
        if event.kind == "done":
            done, result, error = event.data
            done(result, error)
    return False


def test_events_never_show_private_words_in_a_log() -> None:
    from sam.desktop.service import Event

    assert "secret" not in repr(Event("heard", "my secret", {"a": "secret"}))


# Found by the review before the release


def test_forbidding_everything_never_loosens_and_never_asks(service: SamService) -> None:
    """Also for somebody who is more careful than usual."""
    strict = {"confirm": "everything", "approval_seconds": 30, "permissions.system": False}
    service.change({f"pc.{key}": value for key, value in strict.items()})
    _allow(service, {"pc.enabled": True, "pc.permissions.files": True})
    service._key_store().save("k" * 40, "http://192.168.1.5:8123")
    service.forbid_everything()
    pc = service.app.config["pc"]
    assert not pc["enabled"] and not any(pc["permissions"].values())
    assert pc["confirm"] == "everything" and pc["approval_seconds"] == 30
    assert not service._key_store().path.exists()


def test_a_key_is_kept_only_with_its_server(
    service: SamService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sam.devices import home

    monkeypatch.setattr(home.HomeAssistantLink, "states", lambda _self: [])
    _allow(service, {"pc.enabled": True, "pc.permissions.home": True})
    key, store = "n" * 40, service._key_store()
    found = service.connect_home("http://192.168.1.5:8123", key)
    assert not store.path.exists()  # The user may still say no.
    with pytest.raises(NeedsYesError):
        service.change(found)
    assert not store.path.exists()
    service.change({"personality.warmth": "warm"})  # Something else is saved in between.
    assert not store.path.exists()
    _allow(service, service.connect_home("http://192.168.1.5:8123", key))
    assert store.load("http://192.168.1.5:8123") == key
    other = service.connect_home("http://192.168.1.9:8123", "b" * 40)
    service.change({"personality.warmth": "balanced"})  # Saved before the user says yes.
    _allow(service, other)
    assert store.load("http://192.168.1.9:8123") == "b" * 40
    with pytest.raises(SamError, match="another smart-home server"):
        store.load("http://192.168.1.5:8123")  # Such as after going back to older settings.
    assert not list(update.back_up(service.app.paths.root).rglob("key.*"))
    service.app.set_module_enabled("pc_control", False)
    service.reset("pc.home")
    assert not store.path.exists()


def test_a_stop_during_a_change_stays_a_stop(
    service: SamService, rig: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    _wait(lambda: rig["mic"].is_recording)
    apply = service.app.follow_config

    def slow(*args: Any, **more: Any) -> Any:
        service.stop_listening()  # The user presses Stop just now.
        return apply(*args, **more)

    monkeypatch.setattr(service.app, "follow_config", slow)
    service.change({"voice.tts.speed": 1.2})
    time.sleep(0.2)
    assert not service.is_listening and not rig["mic"].is_recording


def test_a_stop_before_the_answer_begins_counts(service: SamService, rig: dict[str, Any]) -> None:
    rig["chat"].answers = [["One ", "two ", "three."]]
    engine = service.app.conversation
    assert engine is not None
    ask = engine.ask

    def slow(*args: Any, **more: Any) -> Any:
        reply = ask(*args, **more)
        service.stop_answer()
        return reply

    engine.ask = slow  # type: ignore[method-assign]
    service.send("Count, please")
    _wait(lambda: not service.is_answering)
    pieces = []
    while not service.events.empty():
        event = service.events.get()
        pieces += [event.text] if event.kind == "piece" else []
    assert len(pieces) <= 1


def test_a_switch_brings_its_own_permissions_back_without_a_second_question(
    service: SamService,
) -> None:
    assert get(service.app.config, "conversation.use_memory", True)
    service.switch_module("memory", False)
    service.switch_module("memory", True)
    assert next(m for m in service.modules() if m["module_id"] == "memory")["enabled"]


def test_wiping_also_removes_the_copies_made_before_updates(service: SamService) -> None:
    service.set_up_memory()
    service.add_note("I like chai")
    copy = update.back_up(service.app.paths.root)
    other = copy.parent / "of the user.txt"
    other.write_text("stays")
    assert (copy / "memory" / "key.envelope").is_file() and service.has_update_copies()
    with pytest.raises(SamError):
        service.delete_all_notes("no")
    assert service.has_update_copies()
    service.delete_all_notes("WIPE SAM MEMORY")
    assert not service.has_update_copies() and other.is_file()
    assert (copy / "local_config.json").exists() == service.app.paths.local_config_file.exists()


def test_a_missing_memory_file_is_told_apart(service: SamService) -> None:
    service.set_up_memory()
    service.add_note("I like chai")
    assert service.memory_state() == "ready"
    service.app.memory_manager.close()  # type: ignore[union-attr]
    next(service.app.paths.root.rglob("memory.sqlite")).unlink()
    assert service.memory_state() == "incomplete"


def test_changes_in_the_terminal_appear_in_the_open_window(desk: Rig) -> None:
    path = desk.window.service.app.paths.local_config_file
    desk.window.save({"personality.warmth": "warm"})
    desk.until(lambda: desk.window.value("personality.warmth") == "warm")
    saved = desk.saved()
    saved["personality"]["warmth"] = "reserved"
    time.sleep(0.05)
    path.write_text(json.dumps(saved), encoding="utf-8")
    desk.until(lambda: desk.window.value("personality.warmth") == "reserved", 6.0)


def test_a_fault_never_stops_the_heartbeat(desk: Rig) -> None:
    window = desk.window

    def broken() -> None:
        raise RuntimeError("oh no")

    window.on_tick = broken
    desk.until(lambda: "RuntimeError" in window._notice.cget("text"))
    window.on_tick = lambda: None
    window.service.tell("done", data=(lambda _r, _e: broken(), None, None))
    window.service.tell("sight", "a page")
    desk.until(lambda: window._sees == "a page")


def test_a_question_does_not_stop_the_heartbeat(desk: Rig) -> None:
    """The line that says the microphone is on must also follow behind an open question."""
    window, beats = desk.window, []

    def ask(*_args: Any, **_more: Any) -> bool:
        window.on_tick = lambda: beats.append(1)
        desk.until(lambda: len(beats) > 2)
        return False

    window.ask = ask  # type: ignore[method-assign]
    window.save({"pc.enabled": True})
    desk.until(lambda: len(beats) > 2)
    window.on_tick = lambda: None


def test_a_full_screen_window_is_not_hidden(desk: Rig) -> None:
    desk.window.tk.state("zoomed")
    desk.window.tk.update()
    assert desk.window._beat() == 150  # Milliseconds, as for any window in view.
    desk.window.tk.withdraw()
    assert desk.window._beat() == 400


def test_the_wheel_scrolls_and_never_changes_a_setting(desk: Rig) -> None:
    desk.window.show("voice")
    desk.settle()
    before = desk.window.service.app.config
    for box in desk.widgets("voice", ttk.Combobox):
        for name in ("<MouseWheel>", "<Shift-MouseWheel>"):
            box.event_generate(name, delta=-120)
    desk.settle()
    assert desk.window.service.app.config == before
    desk.window._wheel(type("E", (), {"widget": ".x.popdown.f.l", "x_root": 1, "y_root": 1,
                                      "delta": 120})())  # fmt: skip


def test_a_low_window_keeps_the_listen_button(desk: Rig) -> None:
    window = desk.window
    window.tk.minsize(1, 1)
    for height, shown in ((420, False), (900, True)):
        window.tk.geometry(f"900x{window.theme.px(height)}")
        desk.until(lambda shown=shown: bool(window._portrait.winfo_ismapped()) is shown)
        bottom = window._listen.winfo_y() + window._listen.winfo_height()
        assert bottom <= window._listen.master.winfo_height()
        last = [b for b in window._listen.master.winfo_children()
                if isinstance(b, ttk.Radiobutton)][-1]  # fmt: skip
        assert last.winfo_y() + last.winfo_height() <= window._listen.winfo_y() or not shown


def test_a_double_click_starts_listening_once(desk: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    pressed: list[int] = []
    monkeypatch.setattr(desk.window, "toggle_listening", lambda: pressed.append(1))
    desk.window._listen.invoke()
    desk.window._listen.invoke()
    assert pressed == [1]


def test_an_old_answer_does_not_reach_a_new_conversation(desk: Rig, rig: dict[str, Any]) -> None:
    rig["chat"].answers = [["Old words ", "and more."], ["A new answer."]]
    rig["chat"].hold = threading.Event()
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._say("First")
    desk.until(rig["chat"].waiting.is_set)
    page._new()
    rig["chat"].hold = None
    desk.until(lambda: not desk.window.service.is_answering)
    page._say("Second")
    desk.until(lambda: "A new answer." in page._text.get("1.0", "end"))
    text = page._text.get("1.0", "end")
    assert "Old words" not in text and "and more" not in text and "First" not in text
    assert page._open == page._old == 0 and page._send.cget("text") == "Send"


def test_spoken_words_stay_above_a_written_answer(desk: Rig, rig: dict[str, Any]) -> None:
    rig["chat"].answers = [["Begin ", "and end."]]
    rig["chat"].hold = threading.Event()
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._say("Tell me")
    desk.until(lambda: "Begin" in page._text.get("1.0", "end"))
    desk.window.service.tell("heard", "Spoken words")
    desk.until(lambda: "Spoken words" in page._text.get("1.0", "end"))
    kept = page.saved()
    assert kept[3][0] == 1
    rig["chat"].hold.set()
    desk.until(lambda: not desk.window.service.is_answering and page._open == 0)
    lines = [x for x in page._text.get("1.0", "end").splitlines() if x]
    assert lines[1:] == ["Tell me", "Spoken words", "Begin and end."]


def test_a_message_that_is_too_long_stays_in_the_field(desk: Rig, rig: dict[str, Any]) -> None:
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._input.insert("1.0", "x" * 8001)
    page._press()
    assert len(page._input.get("1.0", "end-1c")) == 8001 and not rig["chat"].seen
    assert "8,001 characters" in desk.window._notice.cget("text")
    page._input.delete("1.0", "2.0")
    page._input.insert("1.0", "y" * 7000)
    page._press()
    desk.until(lambda: rig["chat"].seen and page._open == 0)
    assert "(5,500 more)" in page._text.get("1.0", "end")
    assert "y" * 7000 in rig["chat"].seen[0][-1].text


def test_devices_are_looked_for_again_only_while_nothing_listens(
    desk: Rig, rig: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[int] = []
    monkeypatch.setattr("sam.voice.audio.find_devices_again", lambda: looked.append(1))
    desk.window.show("voice")
    desk.settle()
    desk.press("voice", "Look for devices again")
    desk.until(lambda: looked)
    service = desk.window.service
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    desk.until(lambda: rig["mic"].is_recording)
    with pytest.raises(SamError, match="stop listening"):
        service.renew_devices()
    assert looked == [1]


def test_a_new_voice_appears_without_a_restart(desk: Rig, temp_workspace: Path) -> None:
    desk.window.show("voice")
    desk.settle()
    texts = {str(x.cget("text")) for x in desk.widgets("voice", ttk.Label)}
    assert any(x.startswith("Speech recognition is not installed") for x in texts)
    (temp_workspace / "data" / "models" / "voice" / "stt" / "faster-whisper-small").mkdir(
        parents=True
    )
    desk.window.show("home")
    desk.window.show("voice")
    desk.settle()
    texts = {str(x.cget("text")) for x in desk.widgets("voice", ttk.Label)}
    assert not any(x.startswith("Speech recognition is not installed") for x in texts)


def test_a_double_click_removes_one_entry(desk: Rig) -> None:
    window = desk.window
    window.service.app.save_pc_config({"sites": ["a.example", "b.example", "c.example"]})
    window.show("permissions")
    desk.settle()
    desk.press("permissions", "Remove")
    desk.until(lambda: len(window.value("pc.sites")) == 2)
    desk.press("permissions", "Remove")
    desk.settle()
    assert len(window.value("pc.sites")) == 2
    window._pressed.clear()  # Later it is a click of its own.
    desk.press("permissions", "Remove")
    desk.until(lambda: len(window.value("pc.sites")) == 1)


def test_the_icon_by_the_clock_tells_that_the_microphone_is_on(
    desk: Rig, rig: dict[str, Any]
) -> None:
    """The window with its yellow line may be closed while SAM waits for her name."""
    window, service = desk.window, desk.window.service
    window.save({"desktop.close_to_tray": True})
    desk.until(lambda: window._tray is not None)
    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    assert window._tray is not None and not window._tray._now[1]
    service.start_listening()
    window.close_button()
    desk.until(lambda: rig["mic"].is_recording and window._tray._now[1])
    assert window._tray._now[0] == "SAM. The microphone is on"
    window._sees = "a window"
    desk.until(lambda: "looking at: a window" in window._tray._now[0])
    window._sees = ""
    service.stop_listening()
    desk.until(lambda: not window._tray._now[1])
    assert window._tray._now[0] == "SAM: Not listening"


# Found when the repairs were checked again


def test_forbidding_everything_knows_what_a_terminal_just_made_stricter(
    service: SamService,
) -> None:
    _allow(service, {"pc.enabled": True, "pc.permissions.files": True})
    terminal = SamApp(root=service.app.paths.root)
    terminal.save_pc_config({"approval_seconds": 30, "confirm": "everything"})
    service.forbid_everything()
    pc = service.app.config["pc"]
    assert not pc["enabled"] and pc["approval_seconds"] == 30 and pc["confirm"] == "everything"


def test_a_moved_avatar_does_not_hide_a_change_from_a_terminal(
    service: SamService, rig: dict[str, Any]
) -> None:
    from types import SimpleNamespace

    service.change({"voice.wake.enabled": True}, confirmed=_reasons(service))
    service.start_listening()
    _wait(lambda: rig["mic"].is_recording)
    SamApp(root=service.app.paths.root).save_wake_config({"enabled": False})
    moved = SimpleNamespace(height=300, position=(5, 5), always_on_top=True)
    service.app._avatar = SimpleNamespace(is_open=True, placement=moved)  # type: ignore[assignment]
    try:
        service._keep_avatar_place()
        assert service.app.config["avatar"]["size"] == 300
        assert service.reload_if_changed() and not service.is_listening
    finally:
        service.app._avatar = None


def test_closing_while_sam_still_starts(temp_workspace: Path) -> None:
    service = SamService(temp_workspace)
    service.close()  # Nothing is registered yet, so there is nothing to ask.
    assert not service.app.running


def test_a_message_sent_while_the_last_conversation_ends_is_not_lost(
    desk: Rig, rig: dict[str, Any]
) -> None:
    rig["chat"].answers = [["Old words ", "and more."], ["A new answer."]]
    rig["chat"].hold = hold = threading.Event()
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    page._say("First")
    desk.until(rig["chat"].waiting.is_set)
    page._new()
    assert page._send.cget("text") == "Send"
    page._input.insert("1.0", "Second")
    page._press()
    page._press()
    rig["chat"].hold = None
    hold.set()
    desk.until(lambda: "A new answer." in page._text.get("1.0", "end"))
    text = page._text.get("1.0", "end")
    assert text.count("Second") == 1 and "Old words" not in text
    assert not page._input.get("1.0", "end").strip()


def test_spoken_words_from_before_do_not_enter_a_new_conversation(desk: Rig) -> None:
    desk.window.show("chat")
    page = desk.window.pages["chat"]
    desk.window.service.tell("heard", "An old question")
    desk.window.service.tell("said", "An old reply")
    page._new()
    desk.window.service.tell("heard", "A new question")
    desk.until(lambda: "A new question" in page._text.get("1.0", "end"))
    assert "old" not in page._text.get("1.0", "end")


def test_yes_and_no_stay_when_the_colors_change(desk: Rig) -> None:
    desk.window.show("chat")
    desk.window.pages["chat"]._show_ask(True)
    desk.window.rebuild()
    page = desk.window.pages["chat"]
    assert page._ask.winfo_manager() == "pack"
    page._new()
    desk.window.rebuild()
    assert not desk.window.pages["chat"]._ask.winfo_manager()


def _dialogs(desk: Rig) -> list[tk.Toplevel]:
    return [c for c in desk.window.tk.winfo_children()
            if isinstance(c, tk.Toplevel) and c.winfo_viewable()]  # fmt: skip


def test_questions_come_one_after_the_other(desk: Rig) -> None:
    window, seen = desk.window, []

    def answer() -> None:
        boxes = _dialogs(desk)
        if boxes:
            seen.append(len(boxes))
            boxes[0].destroy()
        if len(seen) < 2:
            window.tk.after(200, answer)

    window.tk.after(400, answer)
    window.save({"voice.wake.enabled": True})
    window.save({"pc.enabled": True, "pc.permissions.files": True})
    desk.until(lambda: len(seen) == 2 and not window._open_dialogs)
    assert seen == [1, 1]
    assert not window.value("voice.wake.enabled") and not window.value("pc.enabled")


def test_a_question_brings_a_hidden_window_back(desk: Rig) -> None:
    window = desk.window
    window.tk.withdraw()
    state = []

    def close() -> None:
        state.append(window.tk.state())
        _dialogs(desk)[0].destroy()

    window.tk.after(300, close)
    assert window.ask("Please check", "Really?", "Allow") is False
    assert state == ["normal"]


def test_a_press_elsewhere_does_not_swallow_the_microphone_button(desk: Rig) -> None:
    window = desk.window
    assert not window.is_double_click("a list")
    assert window.is_double_click("a list")
    assert not window.is_double_click("listen")


def test_an_answer_for_a_page_that_was_drawn_again(
    desk: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, faults = desk.window, []
    monkeypatch.setattr(window, "_fault", lambda *a: faults.append(a))
    window.tk.report_callback_exception = lambda *a: faults.append(a)
    window.show("models")
    page = window.pages["models"]
    from types import SimpleNamespace

    page._do(lambda _i: None, SimpleNamespace(name="A model", model_id="x"))
    window.show("system")
    monkeypatch.setattr(install, "set_login", lambda *_a: None)
    window.pages["system"]._set_login(True)
    window.rebuild()
    desk.settle()
    assert not faults


def test_the_setup_button_can_be_pressed_again_after_a_fault(
    desk: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = desk.window

    def full() -> None:
        raise SamError("The disk is full.")

    monkeypatch.setattr(window.service, "set_up_memory", full)
    window.show("memory")
    desk.settle()
    page = window.pages["memory"]
    page._create()
    desk.until(lambda: "disk is full" in str(window._notice.cget("text")))
    desk.settle()
    assert not page._set_up.instate(["disabled"])


def test_the_voice_page_follows_what_was_added_meanwhile(
    desk: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = desk.window
    window.show("voice")
    page, drawn = window.pages["voice"], []
    monkeypatch.setattr(page, "_draw_again", lambda: drawn.append(1))
    page.on_return()
    assert not drawn
    monkeypatch.setattr(window.service, "hearing_models", lambda: ["a new one"])
    page.on_return()
    assert drawn
