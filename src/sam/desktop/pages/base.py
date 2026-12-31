"""What all pages have in common."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from functools import partial
from tkinter import ttk
from typing import TYPE_CHECKING, Any

from sam.desktop.service import Event
from sam.desktop.widgets import ScrollPage, control
from sam.settings import Setting
from sam.settings.catalog import on_page

if TYPE_CHECKING:
    from sam.desktop.window import ControlCenter

Options = Sequence[tuple[Any, str]]


class Page(ScrollPage):
    """One page. It is built when it is first shown, and asks nothing before SAM has started."""

    title = ""
    about = ""

    def __init__(self, parent: tk.Misc, window: ControlCenter) -> None:
        super().__init__(parent, window.theme)
        self.window = window
        self.service = window.service
        self.shows: dict[str, Callable[[Any], None]] = {}  # Setting path -> shows a value.
        self._built = False

    def build(self) -> None:
        """Make the parts. Called once, when SAM is ready."""

    def refresh(self) -> None:
        """Show the saved values."""
        for path, show in self.shows.items():
            show(self.window.value(path))

    def on_show(self) -> None:
        if not self._built:
            self._built = True
            self.head(self.title, self.about)
            self.build()
        self.refresh()

    def on_return(self) -> None:
        """Called when the user comes back from another program while the page is shown."""

    def on_hide(self) -> None:
        """Called when another page is shown and when the window closes."""

    def on_tick(self) -> None:
        """Called a few times each second while the page can be seen."""

    def on_event(self, event: Event) -> None:
        """Called for a piece of an answer."""

    def saved(self) -> Any:
        return None

    def restore(self, kept: Any) -> None:
        """Take over what `saved` returned from the same page in other colors."""

    # Settings

    def add_setting(
        self, setting: Setting, options: Options = (), changed: Callable[[Any], None] | None = None
    ) -> None:
        place = self.row(setting.label, setting.help)
        save = changed or (lambda value: self.window.save({setting.path: value}))
        value = self.window.value(setting.path)
        self.shows[setting.path] = control(place, self.theme, setting, value, save, options)

    def add_settings(self, page: str, *, skip: Sequence[str] = ()) -> None:
        """All settings of a page of the catalog, under their headings."""
        for group, settings in on_page(page).items():
            shown = [s for s in settings if s.path not in skip]
            if shown:
                self.heading(group)
                for setting in shown:
                    self.add_setting(setting)

    # Lists with a button at each line

    def listing(self) -> ttk.Frame:
        frame = ttk.Frame(self.body)
        frame.pack(fill="x")
        return frame

    def fill(
        self, frame: ttk.Frame, items: Sequence[tuple[str, str, Any]], action: str,
        command: Callable[[Any], None], empty: str,
    ) -> None:  # fmt: skip
        """Show `(name, details, key)` lines, each with one button."""
        for child in frame.winfo_children():
            child.destroy()
        px = self.theme.px

        def press(key: Any) -> None:
            # After the first click the next entry moves up, right under the mouse.
            if not self.window.is_double_click(str(frame)):
                command(key)

        if not items and empty:
            ttk.Label(frame, text=empty, style="Quiet.TLabel").pack(anchor="w", pady=px(6))
        for name, details, key in items:
            line = ttk.Frame(frame)
            line.pack(fill="x", pady=px(4))
            button = ttk.Button(line, text=action, command=partial(press, key))
            button.pack(side="right")
            ttk.Label(line, text=name).pack(anchor="w")
            if details:
                ttk.Label(line, text=details, style="Quiet.TLabel").pack(anchor="w")

    def ask_text(
        self, title: str, about: str, fields: Sequence[tuple[str, str]], yes: str, *,
        lines: int = 1, secret: str = "", danger: bool = False,
    ) -> list[str] | None:  # fmt: skip
        """Ask for one or more texts. `lines` counts for the last one. None means cancelled."""
        window, px = self.window, self.theme.px
        box, body = window.dialog(title)
        if about:
            ttk.Label(
                body, text=about, style="Quiet.TLabel", wraplength=px(420), justify="left"
            ).pack(anchor="w", pady=(0, px(8)))
        inputs: list[Any] = []
        for number, (label, value) in enumerate(fields):
            ttk.Label(body, text=label).pack(anchor="w", pady=(px(8), px(3)))
            if lines > 1 and number == len(fields) - 1:
                field: Any = text_box(body, window, lines)
                field.insert("1.0", value)
            else:
                field = ttk.Entry(body, width=52, show="•" if label == secret else "")
                field.insert(0, value)
            field.pack(fill="x")
            inputs.append(field)
        result: list[str] | None = None

        def agree() -> None:
            nonlocal result
            result = [
                (f.get("1.0", "end") if isinstance(f, tk.Text) else f.get()).strip() for f in inputs
            ]
            box.destroy()

        window.dialog_buttons(box, body, yes, agree, danger=danger)
        inputs[0].focus_set()
        if lines == 1:
            inputs[-1].bind("<Return>", lambda _e: agree())
        window.wait(box)
        return result


def text_box(parent: tk.Misc, window: ControlCenter, lines: int, width: int = 52) -> tk.Text:
    """A field for several lines, in the colors of the window."""
    theme, c = window.theme, window.theme.colors
    return tk.Text(
        parent, height=lines, width=width, wrap="word", font=theme.body, background=c.field,
        foreground=c.text, insertbackground=c.text, selectbackground=c.accent,
        selectforeground=c.on_accent, relief="flat", highlightthickness=max(1, theme.px(1)),
        highlightbackground=c.line, highlightcolor=c.accent, padx=theme.px(10), pady=theme.px(8),
        undo=True,
    )  # fmt: skip


def table(
    parent: tk.Misc, window: ControlCenter, columns: Sequence[tuple[str, str, int]], rows: int = 8
) -> ttk.Treeview:
    """A list with columns `(key, heading, width)`. The last column takes the rest."""
    px = window.theme.px
    outer = ttk.Frame(parent)
    outer.pack(fill="x", pady=(px(8), px(4)))
    tree = ttk.Treeview(
        outer, columns=[key for key, _, _ in columns], show="headings", height=rows,
        selectmode="browse",
    )  # fmt: skip
    for key, heading, width in columns:
        tree.heading(key, text=heading, anchor="w")
        tree.column(key, width=px(width), anchor="w", stretch=key == columns[-1][0])
    bar = ttk.Scrollbar(outer, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    return tree
