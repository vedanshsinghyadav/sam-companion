"""The first page: what SAM does, may do, and uses right now."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from sam.desktop.pages.base import Page
from sam.desktop.pages.settings import feature_name, mode_title, place_words
from sam.desktop.widgets import choice, switch, wrap
from sam.monitoring.models import ModelState, Usage
from sam.settings.catalog import BY_PATH

_MEASURE_S = 3.0


class HomePage(Page):
    title = "Home"

    def on_show(self) -> None:
        if not self._built:
            self._built = True
            self.build()
        self.refresh()

    def build(self) -> None:
        px = self.theme.px
        self._greeting = ttk.Label(self.body, style="Title.TLabel")
        self._greeting.pack(anchor="w")
        self._summary = self.note()
        self._summary.configure(style="TLabel")

        self._talk, self._avatar = self.buttons(
            ("Chat with SAM", lambda: self.window.show("chat")),
            ("Show the avatar", self._toggle_avatar), main=True,
        )  # fmt: skip

        self.heading("Quick controls")
        place = self.row("Incognito", "SAM neither reads nor writes her memory.")
        self.shows["memory.incognito"] = switch(
            place, False, lambda on: self.window.save({"memory.incognito": on})
        )[1]
        place = self.row("Resource use", BY_PATH["modes.resource_mode"].help)
        self.shows["modes.resource_mode"] = choice(
            place, self.theme, "normal", BY_PATH["modes.resource_mode"].choices,
            lambda mode: self.window.save({"modes.resource_mode": mode}),
        )  # fmt: skip

        self.heading("Right now")
        self._facts: dict[str, ttk.Label] = {}
        for key, name, page in (
            ("mode", "Personality", "personality"), ("model", "AI model", "models"),
            ("voice", "Voice", "voice"), ("avatar", "Avatar", "avatar"),
            ("memory", "Memory", "memory"), ("privacy", "Permissions", "permissions"),
            ("features", "Features", "features"),
        ):  # fmt: skip
            self._facts[key] = self._fact(name, page)

        self.heading("What SAM uses")
        self._use = self.note("Measuring")
        self._use.configure(style="TLabel")
        self._meter = tk.Canvas(
            self.body, height=px(10), background=self.theme.colors.line, highlightthickness=0
        )
        self._meter.pack(fill="x", pady=(px(4), px(4)))
        self._legend = self.note("")
        self._measured, self._measuring = 0.0, False

    def _fact(self, name: str, page: str) -> ttk.Label:
        px = self.theme.px
        line = ttk.Frame(self.body)
        line.pack(fill="x", pady=px(5))
        ttk.Label(line, text=name, width=12).pack(side="left")
        go: Callable[[], None] = lambda: self.window.show(page)  # noqa: E731
        ttk.Button(line, text="Open", command=go).pack(side="right")
        value = ttk.Label(line, justify="left")
        value.pack(side="left", fill="x", expand=True, padx=px(10))
        wrap(value)
        return value

    def refresh(self) -> None:
        super().refresh()
        service, value = self.service, self.window.value
        modules = service.modules()
        on = [m for m in modules if m["enabled"]]
        broken = [feature_name(m) for m in on if m["status"] in ("error", "blocked_dependency")]
        problem = f"{', '.join(broken)}: not working." if broken else ""
        if service.memory_state() in ("needs_help", "incomplete"):
            broken.append("Memory")
            problem = f"{problem} Your notes cannot be opened. The Memory page says why.".strip()
        self._greeting.configure(
            text="Samriddhi needs your attention" if broken else "Samriddhi is ready"
        )
        self._summary.configure(
            text=problem or "Everything runs on this computer. Nothing is sent to a cloud."
        )
        facts = {
            "mode": self._mode(), "voice": self._voice(),
            "avatar": self._avatar_words(), "memory": self._memory(),
            "privacy": self._privacy(),
            "features": "All are on" if len(on) == len(modules) else "Off: "
            + ", ".join(feature_name(m) for m in modules if not m["enabled"]),
        }  # fmt: skip
        for key, text in facts.items():
            self._facts[key].configure(text=text)
        avatar = service.app.avatar
        self._avatar.configure(
            text="Hide the avatar" if avatar is not None and avatar.is_open else "Show the avatar"
        )
        self._avatar.state(["!disabled" if value("modules.avatar.enabled") else "disabled"])
        self._measured = 0.0

    def _mode(self) -> str:
        name = self.window.value("companion.custom_mode") or self.window.value(
            "modes.personality_mode"
        )
        return mode_title(str(name))

    def _voice(self) -> str:
        value = self.window.value
        if not value("modules.voice.enabled"):
            return "Turned off"
        name = str(value("voice.tts.voice")).split("_", 1)[-1].replace("_", " ").title()
        wake = "waits for her name when you press Start listening"
        return f"{name}, " + (wake if value("voice.wake.enabled") else "the wake word is off")

    def _avatar_words(self) -> str:
        avatar = self.service.app.avatar
        if not self.window.value("modules.avatar.enabled"):
            return "Turned off"
        return "On the desktop" if avatar is not None and avatar.is_open else "Hidden"

    def _memory(self) -> str:
        return {
            "off": "Turned off", "incognito": "Incognito, nothing is read or written",
            "not_set_up": "Not set up yet", "needs_help": "Has a problem",
            "incomplete": "Has a problem",
            "ready": "Ready, encrypted with your Windows account",
        }[self.service.memory_state()]  # fmt: skip

    def _privacy(self) -> str:
        value = self.window.value
        if not value("modules.pc_control.enabled") or not value("pc.enabled"):
            return "SAM may do nothing on this PC"
        areas = [name for name, on in value("pc.permissions").items() if on]
        words = f"SAM may use: {', '.join(areas) or 'nothing'}"
        if value("pc.open_apps") == "any" and "apps" in areas:
            words += ". She opens any app without asking"
        return words

    def _toggle_avatar(self) -> None:
        window = self.window
        window.run(self.service.show_avatar, lambda _r: window.tk.after(300, window.refresh))

    # Measuring: only while this page is seen

    def on_tick(self) -> None:
        if self._measuring or time.monotonic() - self._measured < _MEASURE_S:
            return
        self._measuring, self._measured = True, time.monotonic()

        def done(result: tuple[Usage, list[ModelState]]) -> None:
            self._measuring, self._measured = False, time.monotonic()
            if self.winfo_exists():
                self._show_use(*result)

        def failed() -> None:
            self._measuring = False

        models = self.service.models
        self.window.run(lambda: (models.usage(), models.states()), done, lane="look", failed=failed)

    def _show_use(self, use: Usage, states: list[ModelState]) -> None:
        self._use.configure(
            text=f"{use.memory_mb:,.0f} MB of memory and {use.cpu_percent:.0f} % of the processor"
        )
        loaded = [s.name for s in states if s.loaded]
        self._legend.configure(
            text=f"{use.free_mb / 1024:.1f} of {use.total_mb / 1024:.1f} GB are free. "
            + (f"Loaded models: {', '.join(loaded)}." if loaded else "No AI model is loaded.")
        )
        chat = [s for s in states if s.model_id.startswith("chat:")]
        self._facts["model"].configure(text=_model_words(chat))
        bar, colors = self._meter, self.theme.colors
        wide, high = bar.winfo_width(), bar.winfo_height()
        bar.delete("all")
        used = wide * (1 - use.free_mb / use.total_mb)
        own = max(2.0, wide * use.memory_mb / use.total_mb)
        bar.create_rectangle(0, 0, used, high, fill=colors.button_over, width=0)
        bar.create_rectangle(0, 0, own, high, fill=colors.accent, width=0)


def _model_words(chat: list[Any]) -> str:
    if not chat:
        return "Conversation is turned off"
    loaded = next((s for s in chat if s.loaded), None)
    if loaded is not None:
        return f"{loaded.name}, loaded {place_words(loaded.place)}"
    usable = next((s for s in chat if s.problem is None), None)
    if usable is None:
        return f"{chat[0].name} cannot be used: {chat[0].problem}"
    return f"{usable.name}, loads when you talk to SAM"
