"""The few parts that every page is made of."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk
from typing import TYPE_CHECKING, Any

from sam.settings import Kind, Setting

if TYPE_CHECKING:
    from sam.desktop.theme import Theme

_MAX_BUTTONS = 5


class ScrollPage(ttk.Frame):
    """A page that scrolls if it does not fit. Put everything into `body`."""

    def __init__(self, parent: tk.Misc, theme: Theme) -> None:
        super().__init__(parent)
        self.theme = theme
        self._canvas = tk.Canvas(
            self, background=theme.colors.page, highlightthickness=0, takefocus=False
        )
        self._bar = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._bar.set)
        self._bar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self._canvas, padding=(theme.px(36), theme.px(26)))
        inner = self._canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind(
            "<Configure>", lambda _e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(inner, width=min(e.width, theme.px(860))),
        )

    def scroll(self, steps: int) -> None:
        if self.body.winfo_height() > self._canvas.winfo_height():
            self._canvas.yview_scroll(steps, "units")

    def reveal(self, widget: tk.Misc) -> None:
        """Bring the control with the keyboard focus into view."""
        height = self.body.winfo_height()
        view = self._canvas.winfo_height()
        if height <= view:
            return
        top = widget.winfo_rooty() - self.body.winfo_rooty()
        seen = self._canvas.canvasy(0)
        if top < seen or top + widget.winfo_height() > seen + view:
            self._canvas.yview_moveto(max(0, top - view // 3) / height)

    # Building blocks

    def head(self, text: str, about: str = "") -> None:
        ttk.Label(self.body, text=text, style="Title.TLabel").pack(anchor="w")
        if about:
            self.note(about)

    def heading(self, text: str) -> None:
        px = self.theme.px
        ttk.Label(self.body, text=text, style="Head.TLabel").pack(
            anchor="w", pady=(px(26), px(4))
        )

    def note(self, text: str = "", style: str = "Quiet.TLabel") -> ttk.Label:
        label = ttk.Label(self.body, text=text, style=style, justify="left")
        label.pack(anchor="w", fill="x", pady=(self.theme.px(2), self.theme.px(4)))
        wrap(label, self.theme.px(720))
        return label

    def row(self, label: str, about: str = "") -> ttk.Frame:
        """A line with a name and an explanation. Returns the place for its control."""
        px = self.theme.px
        line = ttk.Frame(self.body)
        line.pack(fill="x", pady=(px(9), px(9)))
        control = ttk.Frame(line)
        control.pack(side="right", padx=(px(20), 0))
        words = ttk.Frame(line)
        words.pack(side="left", fill="x", expand=True)
        ttk.Label(words, text=label).pack(anchor="w")
        if about:
            quiet = ttk.Label(words, text=about, style="Quiet.TLabel", justify="left")
            quiet.pack(anchor="w", fill="x")
            wrap(quiet)
        ttk.Frame(self.body, style="Line.TFrame", height=1).pack(fill="x")
        return control

    def buttons(self, *items: tuple[str, Callable[[], None]], main: bool = False) -> list[Any]:
        px = self.theme.px
        line = ttk.Frame(self.body)
        line.pack(anchor="w", pady=(px(10), px(6)))
        made = []
        for number, (text, command) in enumerate(items):
            style = "Main.TButton" if main and number == 0 else "TButton"
            button = ttk.Button(line, text=text, command=command, style=style)
            button.pack(side="left", padx=(0, px(8)))
            made.append(button)
        return made


def wrap(label: ttk.Label, limit: int = 100_000) -> None:
    """Break the text of a label at its own width."""
    label.bind(
        "<Configure>",
        lambda e: label.configure(wraplength=max(80, min(limit, e.width - 4)))
        if abs(int(str(label.cget("wraplength") or 0)) - min(limit, e.width - 4)) > 4
        else None,
    )


Changed = Callable[[Any], None]


def switch(parent: tk.Misc, value: bool, changed: Changed) -> tuple[ttk.Checkbutton, Any]:
    """An on/off control. Returns it and a function that shows another value."""
    state = tk.BooleanVar(parent, value)
    box = ttk.Checkbutton(
        parent, variable=state, style="Switch.TCheckbutton", command=lambda: changed(state.get())
    )
    box.state(["!alternate"])
    box.pack()
    box.shown = state  # type: ignore[attr-defined]  # Tk would forget the variable.
    return box, state.set


def choice(
    parent: tk.Misc, theme: Theme, value: Any, options: Sequence[tuple[Any, str]], changed: Changed
) -> Callable[[Any], None]:
    """Buttons for a few options, a list for many. Returns a function that shows a value."""
    if len(options) <= _MAX_BUTTONS and sum(len(text) for _, text in options) <= 42:
        state = tk.StringVar(parent, str(value))
        by_text = {str(key): key for key, _ in options}
        for key, text in options:
            button = ttk.Radiobutton(
                parent, text=text, value=str(key), variable=state, style="Choice.TRadiobutton",
                command=lambda: changed(by_text[state.get()]),
            )  # fmt: skip
            button.pack(side="left", padx=(theme.px(4), 0))
            button.shown = state  # type: ignore[attr-defined]
        return lambda new: state.set(str(new))
    names = [text for _, text in options]
    keys = [key for key, _ in options]
    box = ttk.Combobox(
        parent, values=names, state="readonly", width=max(18, min(44, max(map(len, names)) + 2))
    )

    def show(new: Any) -> None:
        box.set(names[keys.index(new)] if new in keys else str(new or ""))

    show(value)
    box.pack()

    def chosen(_event: object) -> None:
        box.selection_clear()
        changed(keys[box.current()])

    box.bind("<<ComboboxSelected>>", chosen)
    return show


def slider(
    parent: tk.Misc, theme: Theme, setting: Setting, value: float, changed: Changed
) -> Callable[[Any], None]:
    """A number between two limits. Saved when the knob is let go, not at every pixel."""
    times, whole = setting.shown_times, float(setting.step).is_integer() and setting.high > 2

    def neat(raw: float) -> float | int:
        steps = round((raw - setting.low) / setting.step)
        clean = min(setting.high, setting.low + steps * setting.step)
        return round(clean) if whole else round(clean, 3)

    text = ttk.Label(parent, width=9, anchor="e")
    text.pack(side="right", padx=(theme.px(10), 0))
    last = [neat(float(value))]

    def label(raw: float) -> None:
        text.configure(text=f"{neat(raw) * times:g}{setting.unit}")

    bar = ttk.Scale(
        parent, from_=setting.low, to=setting.high, length=theme.px(190),
        command=lambda raw: label(float(raw)),
    )  # fmt: skip
    bar.pack(side="right")

    def save(_event: object = None) -> None:
        new = neat(float(bar.get()))
        if new != last[0]:
            last[0] = new
            changed(new)

    def step(way: int) -> str:
        bar.set(neat(float(bar.get()) + way * setting.step))
        return "break"

    def show(new: Any) -> None:
        last[0] = neat(float(new))
        bar.set(last[0])
        label(float(last[0]))

    bar.bind("<ButtonRelease-1>", save)
    bar.bind("<FocusOut>", save)
    for key, way in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1)):
        bar.bind(key, lambda _e, way=way: step(way))
    bar.bind("<KeyRelease>", save)
    show(value)
    return show


def control(
    parent: tk.Misc, theme: Theme, setting: Setting, value: Any, changed: Changed,
    options: Sequence[tuple[Any, str]] = (),
) -> Callable[[Any], None]:  # fmt: skip
    """The right control for a setting. Returns a function that shows another value."""
    if setting.kind is Kind.SWITCH:
        return switch(parent, bool(value), changed)[1]  # type: ignore[no-any-return]
    if setting.kind is Kind.NUMBER:
        return slider(parent, theme, setting, float(value), changed)
    return choice(parent, theme, value, options or setting.choices, changed)
