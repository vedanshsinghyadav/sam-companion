"""Colors, fonts, and control shapes. The colors come from Samriddhi's own clothes.

Teal carries the program, and marigold is kept for one thing only: the microphone, the camera,
or the screen is in use.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk

RGB = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Colors:
    side: str  # The panel with Samriddhi.
    side_text: str
    side_chosen: str
    page: str
    field: str
    line: str
    text: str
    quiet: str
    accent: str
    on_accent: str
    button: str
    button_over: str
    live: str  # Marigold: SAM hears or sees something right now.
    danger: str


LIGHT = Colors(
    side="#14595c", side_text="#e4f3f1", side_chosen="#1f7275", page="#f7faf9", field="#ffffff",
    line="#dbe5e3", text="#2b1a1f", quiet="#5c6a6b", accent="#1d7a7c", on_accent="#ffffff",
    button="#e3eeec", button_over="#d3e5e2", live="#f2a93b", danger="#b23a44",
)  # fmt: skip
DARK = Colors(
    side="#0f3f42", side_text="#dcefed", side_chosen="#1a5a5d", page="#231a1e", field="#30252a",
    line="#43363b", text="#f3e9e6", quiet="#b6a6a6", accent="#4fb9ae", on_accent="#10201f",
    button="#3a2d32", button_over="#493a40", live="#f6b551", danger="#f0838a",
)  # fmt: skip


def rgb(color: str) -> RGB:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _mix(back: RGB, front: RGB, share: float) -> RGB:
    return tuple(round(b + (f - b) * share) for b, f in zip(back, front, strict=True))  # type: ignore[return-value]


def windows_is_dark() -> bool:
    """What the user chose for apps in the settings of Windows."""
    try:
        import winreg

        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


class Theme:
    """Applies one set of colors to a window. Making another one replaces it."""

    def __init__(self, root: tk.Tk, choice: str = "auto") -> None:
        self.root = root
        self.dark = self.wants_dark(choice)
        self.colors = DARK if self.dark else LIGHT
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self._images: list[tk.PhotoImage] = []  # Tk drops images that nobody holds.
        families = set(tkfont.families(root))
        text = "Segoe UI Variable Text" if "Segoe UI Variable Text" in families else "Segoe UI"
        head = "Segoe UI Variable Display" if text != "Segoe UI" else "Segoe UI Semibold"
        self.body = (text, 10)
        self.small = (text, 9)
        self.strong = (text, 10, "bold")
        self.heading = (head, 13, "bold")
        self.title = (head, 21)
        self._style()

    @staticmethod
    def wants_dark(choice: str) -> bool:
        return choice == "dark" or (choice == "auto" and windows_is_dark())

    def px(self, size: float) -> int:
        """A size in pixels at the user's Windows scale."""
        return round(size * self.scale)

    def shape(
        self, width: int, height: int, radius: float, fill: str, back: str, edge: str | None = None,
        *, dot: tuple[float, float, str] | None = None,
    ) -> tk.PhotoImage:  # fmt: skip
        """A rounded rectangle with smooth edges, and maybe a dot (center x, radius, color)."""
        inside, behind = rgb(fill), rgb(back)
        border = rgb(edge) if edge else None
        rows: list[str] = []
        edge_size = int(max(radius, self.scale) + 2)  # Behind it, everything looks the same.
        plain = dot is None
        for y in range(height):
            if plain and edge_size < y < height - edge_size:
                rows.append(rows[-1])
                continue
            row: list[str] = []
            dy = max(radius - y - 0.5, y + 0.5 - (height - radius), 0.0)
            for x in range(width):
                if plain and edge_size < x < width - edge_size:
                    row.append(row[-1])
                    continue
                dx = max(radius - x - 0.5, x + 0.5 - (width - radius), 0.0)
                gap = radius - (dx * dx + dy * dy) ** 0.5 if dx and dy else radius - max(dx, dy)
                color = inside
                if border is not None:
                    color = _mix(border, inside, min(1.0, max(0.0, gap - self.scale + 0.5)))
                color = _mix(behind, color, min(1.0, max(0.0, gap + 0.5)))
                if dot is not None:
                    away = ((x + 0.5 - dot[0]) ** 2 + (y + 0.5 - height / 2) ** 2) ** 0.5
                    color = _mix(color, rgb(dot[2]), min(1.0, max(0.0, dot[1] - away + 0.5)))
                row.append("#{:02x}{:02x}{:02x}".format(*color))
            rows.append("{" + " ".join(row) + "}")
        image = tk.PhotoImage(master=self.root, width=width, height=height)
        image.put(" ".join(rows))
        self._images.append(image)
        return image

    def _arrow(self) -> tk.PhotoImage:
        """A small triangle, with room at its right side."""
        c, half = self.colors, self.px(5)
        image = tk.PhotoImage(master=self.root, width=4 * half, height=half + 1)
        for y in range(half):
            image.put(c.quiet, to=(half + y - half // 2, y, 2 * half + half - y - half // 2, y + 1))
        self._images.append(image)
        return image

    def _rounded(
        self, style: ttk.Style, name: str, back: str, *states: tuple[str, str, str | None]
    ) -> None:
        """A stretchable control background: the normal look first, then (state, fill, edge)."""
        size, radius = self.px(18), self.px(6)
        # Tk fills a control with copies of the middle of the picture. A larger middle needs far
        # fewer copies: with the smallest one, painting a page took a second.
        images = [
            self.shape(self.px(120), self.px(40), radius, fill, back, edge)
            for _, fill, edge in states
        ]
        rest = [(state, image) for (state, _, _), image in zip(states[1:], images[1:], strict=True)]
        style.element_create(
            name, "image", images[0], *rest, border=self.px(8), padding=0, sticky="nsew",
            width=size, height=size,
        )  # fmt: skip

    def _style(self) -> None:
        c, px = self.colors, self.px
        style = ttk.Style(self.root)
        # Element names can be used once per base theme, so each set of colors gets its own.
        name = f"sam_{'dark' if self.dark else 'light'}_{len(style.theme_names())}"
        style.theme_create(name, parent="clam")
        style.theme_use(name)
        self.root.configure(background=c.page)
        style.configure(
            ".", background=c.page, foreground=c.text, font=self.body, borderwidth=0,
            focuscolor=c.accent, troughcolor=c.line, selectbackground=c.accent,
            selectforeground=c.on_accent, fieldbackground=c.field, insertcolor=c.text,
        )  # fmt: skip
        for label, font, color in (
            ("Title.TLabel", self.title, c.text), ("Head.TLabel", self.heading, c.text),
            ("Quiet.TLabel", self.small, c.quiet), ("Strong.TLabel", self.strong, c.text),
            ("Danger.TLabel", self.small, c.danger),
        ):  # fmt: skip
            style.configure(label, font=font, foreground=color, background=c.page)
        for label, font in (("Side.TLabel", self.small), ("SideStrong.TLabel", self.strong)):
            style.configure(label, font=font, foreground=c.side_text, background=c.side)
        style.configure("Live.TLabel", background=c.live, foreground="#2b1a1f", font=self.strong)
        style.configure("Side.TFrame", background=c.side)
        style.configure("Line.TFrame", background=c.line)
        style.configure("Live.TFrame", background=c.live)

        def button(kind: str, back: str, fill: str, over: str, text: str, edge: str) -> None:
            self._rounded(
                style, f"{kind}.bg", back,
                ("", fill, None), ("disabled", back, c.line), ("pressed", over, edge),
                ("focus", fill, edge), ("active", over, None),
            )  # fmt: skip
            style.layout(kind, [(f"{kind}.bg", {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})]})]})])  # fmt: skip
            style.configure(
                kind, padding=(px(14), px(7)), foreground=text, background=back, anchor="center"
            )
            style.map(kind, foreground=[("disabled", c.quiet)], background=[])

        button("TButton", c.page, c.button, c.button_over, c.text, c.accent)
        button("Main.TButton", c.page, c.accent, _hex(_mix(rgb(c.accent), rgb(c.text), 0.15)),
               c.on_accent, c.text)  # fmt: skip
        button("Danger.TButton", c.page, c.button, c.button_over, c.danger, c.danger)
        button("Side.TButton", c.side, c.side_chosen, _hex(_mix(rgb(c.side_chosen),
               rgb("#ffffff"), 0.12)), c.side_text, "#ffffff")  # fmt: skip

        # One of several choices, and the list of pages.
        for kind, back, fill, chosen, text, text_on, edge in (
            ("Choice.TRadiobutton", c.page, c.button, c.accent, c.text, c.on_accent, c.text),
            ("Nav.TRadiobutton", c.side, c.side, c.side_chosen, c.side_text, "#ffffff", "#ffffff"),
        ):
            over = c.button_over if back == c.page else _hex(_mix(rgb(c.side), rgb(chosen), 0.5))
            self._rounded(
                style, f"{kind}.bg", back,
                ("", fill, None), ("selected focus", chosen, edge), ("selected", chosen, None),
                ("focus", fill, edge), ("active", over, None),
            )  # fmt: skip
            style.layout(kind, [(f"{kind}.bg", {"sticky": "nsew", "children": [
                ("Radiobutton.padding", {"sticky": "nsew", "children": [
                    ("Radiobutton.label", {"sticky": "nsew"})]})]})])  # fmt: skip
            style.configure(kind, foreground=text, background=back, padding=(px(12), px(6)))
            style.map(kind, foreground=[("selected", text_on)], background=[])
        style.configure("Nav.TRadiobutton", anchor="w", padding=(px(14), px(6)))

        # On or off.
        wide, high = px(40), px(22)
        off = self.shape(wide, high, high / 2, c.page, c.page, c.quiet,
                         dot=(high / 2, high / 4, c.quiet))  # fmt: skip
        on = self.shape(wide, high, high / 2, c.accent, c.page,
                        dot=(wide - high / 2, high / 3.2, c.on_accent))  # fmt: skip
        on_focus = self.shape(wide, high, high / 2, c.accent, c.page, c.text,
                              dot=(wide - high / 2, high / 3.2, c.on_accent))  # fmt: skip
        off_focus = self.shape(wide, high, high / 2, c.button, c.page, c.accent,
                               dot=(high / 2, high / 4, c.text))  # fmt: skip
        style.element_create(
            "Switch.shape", "image", off, ("selected focus", on_focus), ("selected", on),
            ("focus", off_focus), sticky="",
        )  # fmt: skip
        style.layout("Switch.TCheckbutton", [("Switch.shape", {"sticky": ""})])

        # Sliders.
        knob = px(18)
        knobs = [self.shape(knob, knob, knob / 2, color, c.page) for color in (c.accent, c.text)]
        style.element_create("Sam.slider", "image", knobs[0], ("focus", knobs[1]), sticky="")
        track = self.shape(px(120), px(4), px(2), c.line, c.page)
        style.element_create(
            "Sam.trough", "image", track, border=(px(3), 0), sticky="ew", width=px(12)
        )
        style.layout("Horizontal.TScale", [
            ("Sam.trough", {"sticky": "ew"}), ("Sam.slider", {"side": "left", "sticky": ""}),
        ])  # fmt: skip

        # Fields and lists.
        for kind in ("TEntry", "TCombobox"):
            self._rounded(
                style, f"{kind}.bg", c.page, ("", c.field, c.line), ("focus", c.field, c.accent)
            )
        style.element_create("Sam.downarrow", "image", self._arrow(), padding=0, sticky="")
        style.layout("TEntry", [("TEntry.bg", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [
                ("Entry.textarea", {"sticky": "nsew"})]})]})])  # fmt: skip
        style.layout("TCombobox", [("TCombobox.bg", {"sticky": "nsew", "children": [
            ("Sam.downarrow", {"side": "right", "sticky": ""}),
            ("Combobox.padding", {"sticky": "nsew", "children": [
                ("Combobox.textarea", {"sticky": "nsew"})]})]})])  # fmt: skip
        style.configure("TEntry", padding=(px(10), px(7)), foreground=c.text)
        style.configure("TCombobox", padding=(px(10), px(6)), foreground=c.text,
                        background=c.field)  # fmt: skip
        style.map("TCombobox", fieldbackground=[("readonly", c.field)], background=[],
                  foreground=[("readonly", c.text)], selectbackground=[("readonly", c.field)],
                  selectforeground=[("readonly", c.text)])  # fmt: skip
        for option, value in (("background", c.field), ("foreground", c.text),
                              ("selectBackground", c.accent), ("selectForeground", c.on_accent),
                              ("font", self.body)):  # fmt: skip
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)
        style.configure("Treeview", background=c.field, fieldbackground=c.field,
                        foreground=c.text, rowheight=px(30), borderwidth=0)  # fmt: skip
        style.configure("Treeview.Heading", background=c.page, foreground=c.quiet, relief="flat",
                        font=self.small, padding=(px(6), px(5)))  # fmt: skip
        style.map("Treeview", background=[("selected", c.accent)],
                  foreground=[("selected", c.on_accent)])  # fmt: skip
        style.map("Treeview.Heading", background=[("active", c.page)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
        bars = [self.shape(px(10), px(120), px(3), color, c.page) for color in (c.line, c.quiet)]
        nothing = self.shape(px(10), px(120), 0, c.page, c.page)
        style.element_create(
            "Sam.thumb", "image", bars[0], ("disabled", nothing), ("active", bars[1]),
            border=px(4), padding=0, sticky="nsew", height=px(18),
        )  # fmt: skip
        thumb = ("Sam.thumb", {"expand": "1", "sticky": "nsew"})
        style.layout("Vertical.TScrollbar", [
            ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [thumb]}),
        ])  # fmt: skip
        style.configure("Vertical.TScrollbar", troughcolor=c.page, bordercolor=c.page)


def _hex(color: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)
