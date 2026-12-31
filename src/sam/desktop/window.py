"""The window itself: the panel with Samriddhi, the pages, and what they share."""

from __future__ import annotations

import gc
import logging
import time
import tkinter as tk
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from tkinter import ttk
from typing import Any

from sam.avatar.expressions import AvatarState
from sam.desktop import native
from sam.desktop.pages import PAGES, Page
from sam.desktop.portrait import as_ppm, face_of
from sam.desktop.service import Event, SamService, explain
from sam.desktop.theme import Theme
from sam.settings import NeedsYesError
from sam.settings.engine import get
from sam.voice.activation import ActivationState

logger = logging.getLogger("sam.desktop")
ICON = Path(__file__).parent / "sam.ico"
LIVE_ICON = ICON.with_name("sam-live.ico")
_BUSY_MS, _CALM_MS, _HIDDEN_MS = 30, 150, 400
_NOTICE_S = 9.0
_LOOK_AT_FILE_S = 2.0
_PRESS_AGAIN_S = 0.5
_NEXT_QUESTION_MS = 150
_TIDY_COUNT, _TIDY_ALL_S = 5000, 60.0
_FACES = {
    ActivationState.STANDBY: AvatarState.IDLE,
    ActivationState.WAKE_DETECTED: AvatarState.LISTENING,
    ActivationState.LISTENING: AvatarState.LISTENING,
    ActivationState.INTERRUPTIBLE: AvatarState.SPEAKING,
    ActivationState.PROCESSING: AvatarState.THINKING,
    ActivationState.SPEAKING: AvatarState.SPEAKING,
    ActivationState.MUTED: AvatarState.MUTED,
    ActivationState.ERROR: AvatarState.ERROR,
}
_WORDS = {
    ActivationState.DISABLED: "Not listening",
    ActivationState.STANDBY: "Waiting for her name",
    ActivationState.WAKE_DETECTED: "Heard her name",
    ActivationState.LISTENING: "Listening to you",
    ActivationState.PROCESSING: "Thinking",
    ActivationState.SPEAKING: "Speaking",
    ActivationState.RETURNING: "Waiting for her name",
    ActivationState.INTERRUPTIBLE: "Speaking, you can interrupt",
    ActivationState.MUTED: "Microphone off, muted",
    ActivationState.ERROR: "Listening has a problem",
}


def _new_window() -> tk.Tk:
    """Tk reads its own files at each start, and now and then a virus scanner holds one of them."""
    for wait_s in (0.2, 0.5):
        try:
            return tk.Tk(className="SAM")
        except tk.TclError:
            time.sleep(wait_s)
    return tk.Tk(className="SAM")


def _say(label: Any, text: str) -> None:
    """Change a text only if it is another one, because each change paints the control anew."""
    if label.cget("text") != text:
        label.configure(text=text)


class ControlCenter:
    """SAM's window. Everything here runs in the main thread."""

    def __init__(
        self, root: Path, *, was_called: Callable[[], bool] = lambda: False,
        safe: bool = False, hidden: bool = False, minimized: bool = False,
    ) -> None:  # fmt: skip
        self.service = SamService(root)
        self.safe = safe  # After repeated crashes: start nothing by itself.
        self.ready = False
        self.failed = ""
        self.restart = False  # Open SAM again after the window has closed.
        self.on_tick: Callable[[], None] = lambda: None
        self._minimized = minimized
        self._was_called = was_called
        self._closing = False
        self._tray: native.TrayIcon | None = None
        self._faces: dict[tuple[str, int], tk.PhotoImage] = {}
        self._face = ""
        self._notice_until = 0.0
        self._sees = ""
        self._looked_at_file = 0.0
        self._pressed: dict[str, float] = {}
        self._open_dialogs = 0
        self.pages: dict[str, Page] = {}
        self.shown = ""

        # Parts of a window may only be freed by the thread that made them, but Python tidies up
        # in whatever thread happens to run. So this window does it itself; see `_tidy`.
        gc.disable()
        self._tidied = time.monotonic()
        self.tk = _new_window()
        self.tk.withdraw()
        self.tk.title("SAM")
        self.tk.report_callback_exception = self._fault
        if ICON.is_file():
            self.tk.iconbitmap(default=str(ICON))
        self.tk.protocol("WM_DELETE_WINDOW", self.close_button)
        self.theme = Theme(self.tk, self._saved_theme())
        self._place_window()
        self._build()
        self.show("home")
        if minimized:
            self.tk.iconify()
        elif not hidden:
            self.tk.deiconify()
        self.service.do("settings", self.service.open, self._opened)
        self.tk.after(_BUSY_MS, self._tick)

    def _saved_theme(self) -> str:
        """The colors are needed before SAM has started."""
        loaded = self.service.app.config_manager.load(recover=True)
        return str(get(loaded.config, "desktop.theme", "auto"))

    def _place_window(self) -> None:
        px, tk_root = self.theme.px, self.tk
        wide = min(px(1060), tk_root.winfo_screenwidth() - px(40))
        high = min(px(740), tk_root.winfo_screenheight() - px(90))
        left = (tk_root.winfo_screenwidth() - wide) // 2
        top = max(0, (tk_root.winfo_screenheight() - high) // 2 - px(20))
        tk_root.geometry(f"{wide}x{high}+{left}+{top}")
        tk_root.minsize(min(px(760), wide), min(px(480), high))

    # The frame around the pages

    def _build(self) -> None:
        px, c = self.theme.px, self.theme.colors
        self._frame = ttk.Frame(self.tk)
        self._frame.pack(fill="both", expand=True)
        side = ttk.Frame(self._frame, style="Side.TFrame", width=px(224))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        # Packed first, so that this button is never the part that a low window cuts off.
        self._listen = ttk.Button(side, style="Side.TButton", command=self.press_listen)
        self._listen.pack(side="bottom", fill="x", padx=px(12), pady=px(16))
        self._portrait = tk.Label(side, background=c.side, borderwidth=0)
        self._portrait.pack(pady=(px(18), px(6)))
        self._doing = ttk.Label(side, style="SideStrong.TLabel", anchor="center")
        self._doing.pack(fill="x", pady=(0, px(12)))
        self._nav = tk.StringVar(self.tk, self.shown or "home")
        for name, page in PAGES.items():
            button = ttk.Radiobutton(
                side, text=page.title, value=name, variable=self._nav,
                style="Nav.TRadiobutton", command=partial(self.show, name),
            )  # fmt: skip
            button.pack(fill="x", padx=px(12), pady=px(1))
        side.bind("<Configure>", self._fit_portrait)

        self._right = ttk.Frame(self._frame)
        self._right.pack(side="left", fill="both", expand=True)
        self._live = ttk.Label(self._right, style="Live.TLabel", padding=(px(36), px(7)))
        self._bar = ttk.Frame(self._right)
        ttk.Frame(self._bar, style="Line.TFrame", height=1).pack(fill="x")
        close = ttk.Button(self._bar, text="Close", command=self._hide_notice)
        close.pack(side="right", padx=px(14), pady=px(8))
        self._notice = ttk.Label(self._bar, padding=(px(36), px(12)), justify="left")
        self._notice.pack(side="left", fill="x", expand=True)
        self._notice.bind("<Configure>", lambda e: self._notice.configure(wraplength=e.width - 60))
        self._area = ttk.Frame(self._right)
        self._area.pack(fill="both", expand=True)
        self.tk.unbind_all("<MouseWheel>")
        self.tk.bind_all("<MouseWheel>", self._wheel)
        for turned in ("<MouseWheel>", "<Shift-MouseWheel>"):
            # Scrolling a page must not change a setting that happens to be under the mouse.
            self.tk.unbind_class("TCombobox", turned)
        self.tk.bind("<FocusIn>", self._focus)
        for number, name in enumerate(list(PAGES)[:9], 1):
            self.tk.bind(f"<Control-Key-{number}>", lambda _e, name=name: self.show(name))
        self.tk.update_idletasks()
        native.dark_title(self.tk.winfo_id(), True, c.side)
        self._show_state()

    def _fit_portrait(self, event: Any) -> None:
        """In a low window the list of pages is more useful than the picture."""
        needed = self.theme.px(150) + sum(
            child.winfo_reqheight() + self.theme.px(4)
            for child in event.widget.winfo_children() if child is not self._portrait
        )  # fmt: skip
        fits, shown = event.height >= needed, bool(self._portrait.winfo_manager())
        if fits and not shown:
            self._portrait.pack(before=self._doing, pady=(self.theme.px(18), self.theme.px(6)))
        elif shown and not fits:
            self._portrait.pack_forget()

    def rebuild(self) -> None:
        """Draw everything again, in other colors."""
        kept = self.pages["chat"].saved() if "chat" in self.pages else None
        shown = self.shown
        self._frame.destroy()
        self.pages, self.shown, self._face = {}, shown, ""
        self._faces.clear()
        self.theme = Theme(self.tk, str(get(self.config, "desktop.theme", "auto")))
        self._build()
        if kept is not None:
            self._page("chat").restore(kept)
        self.show(shown)

    def _page(self, name: str) -> Page:
        if name not in self.pages:
            self.pages[name] = PAGES[name](self._area, self)
        return self.pages[name]

    def show(self, name: str) -> None:
        page = self._page(name)
        if self.shown in self.pages and self.shown != name:
            self.pages[self.shown].pack_forget()
            self.pages[self.shown].on_hide()
        self.shown = name
        self._nav.set(name)
        page.pack(fill="both", expand=True)
        if self.ready:
            page.on_show()

    def _wheel(self, event: Any) -> None:
        try:
            where = self.tk.winfo_containing(event.x_root, event.y_root)
        except KeyError:  # The open list of a field belongs to Tk itself and scrolls by itself.
            return
        if isinstance(event.widget, str) or isinstance(where, (tk.Text, ttk.Treeview, tk.Listbox)):
            return  # They scroll by themselves.
        page = self.pages.get(self.shown)
        if page is not None and event.widget.winfo_toplevel() is self.tk:
            page.scroll(-round(event.delta / 40))

    def _focus(self, event: Any) -> None:
        if event.widget is self.tk:
            if self.ready:
                self.service.do("settings", self.service.reload_if_changed, self._ignore)
                if (page := self.pages.get(self.shown)) is not None:
                    page.on_return()
        elif (page := self.pages.get(self.shown)) is not None:
            page.reveal(event.widget)

    # What the pages use

    @property
    def config(self) -> dict[str, Any]:
        return self.service.app.config

    def value(self, path: str) -> Any:
        return get(self.config, path)

    def notice(self, text: str) -> None:
        """One line at the bottom, for a while."""
        self._notice.configure(text=text)
        self._bar.pack(side="bottom", fill="x", before=self._area)
        self._notice_until = time.monotonic() + max(_NOTICE_S, len(text) / 12)

    def _hide_notice(self) -> None:
        self._bar.pack_forget()
        self._notice_until = 0.0

    def _ignore(self, _result: Any, error: BaseException | None) -> None:
        if error is not None:
            self.notice(explain(error))

    def run(
        self, work: Callable[[], Any], done: Callable[[Any], None] | None = None, *,
        lane: str = "work", failed: Callable[[], None] | None = None,
    ) -> None:  # fmt: skip
        """Do something slow in the background, then `done` here. Problems are shown."""

        def finished(result: Any, error: BaseException | None) -> None:
            if error is not None:
                self.notice(explain(error))
                if failed is not None:
                    failed()
            elif done is not None:
                done(result)

        self.service.do(lane, work, self._later(finished))

    def _later(
        self, finished: Callable[[Any, Any], None], wait_ms: int = 0
    ) -> Callable[[Any, Any], None]:
        """Run it outside of `_tick`. If it asks something, the window lives on behind it."""

        def soon(result: Any, error: BaseException | None) -> None:
            self.tk.after(
                wait_ms, lambda: None if self._closing else finished(result, error)
            )

        return soon

    def save(self, changes: Mapping[str, Any], done: Callable[[], None] | None = None) -> None:
        self.save_with(lambda yes: self.service.change(changes, confirmed=yes), done)

    def save_with(
        self, save: Callable[[tuple[str, ...]], Any], done: Callable[[], None] | None = None,
        yes: tuple[str, ...] = (),
    ) -> None:  # fmt: skip
        """Save, and ask first if the change lets SAM do, hear, or keep more than before."""

        def finished(_result: Any, error: BaseException | None) -> None:
            if isinstance(error, NeedsYesError):
                if self._open_dialogs:  # One question after the other.
                    self._later(finished, _NEXT_QUESTION_MS)(None, error)
                    return
                what = "\n".join(f"•  {reason[0].upper()}{reason[1:]}." for reason in error.reasons)
                if self.ask("Please check", f"After this change:\n\n{what}", "Allow"):
                    self.save_with(save, done, tuple(error.reasons))
                    return
            elif error is not None:
                self.notice(explain(error))
            self.refresh()
            if error is None and done is not None:
                done()

        self.service.do("settings", lambda: save(yes), self._later(finished))

    def refresh(self) -> None:
        """Show the saved values, also after a change that was refused."""
        page = self.pages.get(self.shown)
        if page is not None and self.ready:
            page.refresh()

    def ask(self, title: str, text: str, yes: str, *, danger: bool = False) -> bool:
        """A question with two answers. Escape and closing mean no."""
        answer = [False]
        box, body = self.dialog(title)
        label = ttk.Label(body, text=text, justify="left", wraplength=self.theme.px(420))
        label.pack(anchor="w")

        def agree() -> None:
            answer[0] = True
            box.destroy()

        self.dialog_buttons(box, body, yes, agree, danger=danger)
        self.wait(box)
        return answer[0]

    def dialog(self, title: str) -> tuple[tk.Toplevel, ttk.Frame]:
        px, box = self.theme.px, tk.Toplevel(self.tk, background=self.theme.colors.page)
        box.withdraw()
        box.title(title)
        box.transient(self.tk)
        box.resizable(False, False)
        body = ttk.Frame(box, padding=(px(26), px(22)))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="Head.TLabel").pack(anchor="w", pady=(0, px(10)))
        box.bind("<Escape>", lambda _e: box.destroy())
        return box, body

    def dialog_buttons(
        self, box: tk.Toplevel, body: ttk.Frame, yes: str, agree: Callable[[], None], *,
        danger: bool = False,
    ) -> None:  # fmt: skip
        px, line = self.theme.px, ttk.Frame(body)
        line.pack(anchor="e", pady=(px(20), 0))
        no = ttk.Button(line, text="Cancel", command=box.destroy)
        style = "Danger.TButton" if danger else "Main.TButton"
        ttk.Button(line, text=yes, command=agree, style=style).pack(side="left")
        no.pack(side="left", padx=(px(8), 0))
        no.focus_set()  # Enter must not allow anything by accident.
        for button in line.winfo_children():
            button.bind("<Return>", lambda e: e.widget.invoke())

    def wait(self, box: tk.Toplevel) -> None:
        """Show a dialog in the middle of the window until it is closed."""
        if self.tk.state() in ("withdrawn", "iconic"):  # Nobody could see it.
            self.bring_back()
        before = self.tk.grab_current()
        box.update_idletasks()
        left = self.tk.winfo_rootx() + (self.tk.winfo_width() - box.winfo_reqwidth()) // 2
        top = self.tk.winfo_rooty() + (self.tk.winfo_height() - box.winfo_reqheight()) // 3
        box.geometry(f"+{max(0, left)}+{max(0, top)}")
        box.deiconify()
        native.dark_title(box.winfo_id(), self.theme.dark, self.theme.colors.page)
        box.grab_set()
        self._open_dialogs += 1
        try:
            self.tk.wait_window(box)
        finally:
            self._open_dialogs -= 1
        if before is not None and before.winfo_exists():
            before.grab_set()  # Another question is still open below this one.

    # Listening and what Samriddhi shows

    def press_listen(self) -> None:
        """The button. The second click of a double click would undo the first one."""
        if not self.is_double_click("listen"):
            self.toggle_listening()

    def is_double_click(self, button: str) -> bool:
        """Whether this press comes right after another one there, so nobody can have meant it."""
        now, before = time.monotonic(), self._pressed.get(button, float("-inf"))
        if now - before <= _PRESS_AGAIN_S:
            return True
        self._pressed[button] = now
        return False

    def toggle_listening(self) -> None:
        if not self.ready:
            return
        if self.service.is_listening:
            self.run(self.service.stop_listening, lane="voice")
        elif not self.value("modules.voice.enabled"):
            self.notice("Voice is turned off. Turn it on under Features.")
        elif not self.value("voice.wake.enabled"):
            self.save({"voice.wake.enabled": True}, self._listen_if_allowed)
        else:
            self.run(self.service.start_listening, lane="voice")

    def _listen_if_allowed(self) -> None:
        if self.value("voice.wake.enabled"):
            self.run(self.service.start_listening, lane="voice")

    def _show_state(self) -> None:
        state = self.service.listening_state
        words = _WORDS.get(state, "")
        face = _FACES.get(state, AvatarState.IDLE)
        if self.failed:
            words, face = "SAM could not start", AvatarState.ERROR
        elif not self.ready:
            words = "Starting"
        elif self.service.is_answering:
            words, face = "Answering", AvatarState.THINKING
        listening = self.service.is_listening
        _say(self._doing, words)
        _say(self._listen, "Stop listening" if listening else "Start listening")
        self._draw_face(face_of(face).value, face)
        using = ["The microphone is on"] if self.service.microphone_on else []
        using += [f"SAM is looking at: {self._sees}"] if self._sees else []
        if self._tray is not None:  # The window and its yellow line may be closed.
            self._tray.show(". ".join(["SAM", *using]) if using else f"SAM: {words}", bool(using))
        if using:
            _say(self._live, ".  ".join(using) + ".")
            if not self._live.winfo_ismapped():
                self._live.pack(fill="x", before=self._area)
        elif self._live.winfo_ismapped():
            self._live.pack_forget()

    def _draw_face(self, name: str, state: AvatarState) -> None:
        if name == self._face:
            return
        self._face = name
        size = self.theme.px(124)
        if (name, size) not in self._faces:
            c = self.theme.colors
            try:
                data = as_ppm(size, face_of(state), c.side_chosen, c.side)
            except Exception as exc:  # A missing picture must not stop the window.
                logger.warning("The portrait could not be drawn (%s).", type(exc).__name__)
                return
            self._faces[name, size] = tk.PhotoImage(master=self.tk, data=data, format="ppm")
        self._portrait.configure(image=self._faces[name, size])

    # Events

    def _opened(self, _health: Any, error: BaseException | None) -> None:
        if error is not None:
            self.failed = explain(error)
            self.notice(self.failed)
            self._show_state()
            return
        self.ready = True
        for warning in self.service.app.startup_warnings:
            self.notice(warning)
        self._show_state()
        self._follow_tray()
        if self._minimized and self._tray is not None:
            self.tk.withdraw()
        self.show(self.shown)
        if self.safe:
            self.notice("SAM ended unexpectedly several times, so nothing was started by itself.")
            return
        if self.value("desktop.listen_on_start") and self.value("voice.wake.enabled"):
            self.run(self.service.start_listening, lane="voice")
        if self.value("avatar.enabled"):
            self.run(self._open_avatar, lane="settings")

    def _open_avatar(self) -> None:
        if problem := self.service.app.open_avatar():
            self.service.tell("problem", problem)

    def _handle(self, event: Event) -> None:
        if event.kind == "done":
            done, result, error = event.data
            done(result, error)
        elif event.kind in ("problem", "notice"):
            self.notice(event.text)
        elif event.kind == "sight":
            self._sees = event.text
        elif event.kind == "settings":
            theme = str(self.value("desktop.theme"))
            if self.theme.dark != Theme.wants_dark(theme):
                self.rebuild()
            self._follow_tray()
            self.refresh()
        elif event.kind == "tray":
            self._from_tray(event.text)
        elif event.kind in ("piece", "answered", "heard", "said", "fresh"):
            self._page("chat").on_event(event)

    def _tick(self) -> None:
        """The heartbeat. A fault in one part must never stop it."""
        if self._closing:
            return
        pause = _CALM_MS
        try:
            pause = self._beat()
        except Exception as exc:
            self._fault(type(exc), exc, exc.__traceback__)
        finally:
            if not self._closing:
                self.tk.after(pause, self._tick)

    def _beat(self) -> int:
        """Do what has come in. Returns after how many milliseconds to look again."""
        count = 0
        while count < 200 and not self.service.events.empty():
            event = self.service.events.get()
            try:
                self._handle(event)
            except Exception as exc:
                self._fault(type(exc), exc, exc.__traceback__)
            count += 1
            if self._closing:
                return _CALM_MS
        if self._was_called():
            self.bring_back()
        self._show_state()
        if self._notice_until and time.monotonic() > self._notice_until:
            self._hide_notice()
        if self.ready:
            self.service.look_after_memory()
            self.on_tick()
            if time.monotonic() - self._looked_at_file > _LOOK_AT_FILE_S:
                self._looked_at_file = time.monotonic()
                if self.service.settings_changed():  # Such as by a command in the terminal.
                    self.service.do("settings", self.service.reload_if_changed, self._ignore)
        self._tidy()
        hidden = self.tk.state() in ("withdrawn", "iconic")  # "zoomed" fills the screen.
        if not hidden and self.ready and self.shown in self.pages:
            self.pages[self.shown].on_tick()
        busy = count or self.service.is_answering
        return _BUSY_MS if busy else _HIDDEN_MS if hidden else _CALM_MS

    def _tidy(self) -> None:
        if time.monotonic() - self._tidied > _TIDY_ALL_S:
            gc.collect()
            self._tidied = time.monotonic()
        elif gc.get_count()[0] > _TIDY_COUNT:
            gc.collect(1)

    def _fault(self, kind: type[BaseException], value: BaseException, trace: Any) -> None:
        """A bug in one page is shown and logged; the window goes on."""
        logger.error("A fault in the window (%s).", kind.__name__, exc_info=(kind, value, trace))
        if not self._closing:
            self.notice(f"This did not work ({kind.__name__}). Details are in the log.")

    # The icon by the clock, and the end

    def _follow_tray(self) -> None:
        wanted = bool(self.value("desktop.close_to_tray"))
        if wanted and self._tray is None:
            self._tray = native.TrayIcon(
                ICON, LIVE_ICON, self._tray_menu, lambda key: self.service.tell("tray", key)
            )
        elif not wanted and self._tray is not None:
            self._tray.close()
            self._tray = None

    def _tray_menu(self) -> list[tuple[str, str]]:
        listen = "Stop listening" if self.service.is_listening else "Start listening"
        return [("show", "Open SAM"), ("listen", listen), ("quit", "Quit SAM")]

    def _from_tray(self, key: str) -> None:
        if key == "quit":
            self.quit()
        elif key == "listen":
            self.toggle_listening()
        else:
            self.bring_back()

    def bring_back(self) -> None:
        self.tk.deiconify()
        self.tk.lift()
        self.tk.focus_force()

    def close_button(self) -> None:
        if self._tray is not None and self._tray.is_shown:
            self.tk.withdraw()
        else:
            self.quit()

    def quit(self) -> None:
        """Close the window at once, then free everything SAM uses."""
        if self._closing:
            return
        self._closing = True
        for page in self.pages.values():
            page.on_hide()
        self.tk.withdraw()
        self.tk.update_idletasks()
        if self._tray is not None:
            self._tray.close()
        try:
            self.service.close()
        finally:
            self.tk.destroy()
            self.pages.clear()
            gc.collect()
            gc.enable()

    def start_again(self) -> None:
        self.restart = True
        self.quit()

    def run_window(self) -> None:
        self.tk.mainloop()
