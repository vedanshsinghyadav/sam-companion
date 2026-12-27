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
    desk.window.save({"voice.wake.enabled": True})
    desk.window.service.change({"voice.wake.enabled": True},
                               confirmed=_reasons(desk.window.service))  # fmt: skip
    desk.window.service.start_listening()
    desk.until(lambda: rig["mic"].is_recording)
    desk.window.ask = lambda *_a, **_k: False  # type: ignore[method-assign]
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
