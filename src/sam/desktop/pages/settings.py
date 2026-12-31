"""Personality, voice, avatar, AI models, and features."""

from __future__ import annotations

import re
from functools import partial
from tkinter import ttk
from typing import Any

from sam.core.errors import SamError
from sam.desktop.pages.base import Options, Page
from sam.desktop.widgets import choice, switch, wrap
from sam.monitoring.models import ModelState
from sam.settings.catalog import on_page

_MODES = {
    "companion": ("Companion", "Warm, caring, and playful."),
    "best_friend": ("Best friend", "Casual and honest. Says it when she disagrees."),
    "assistant": ("Professional", "Straight to the point, no small talk."),
    "teacher": ("Teacher", "Explains step by step with an example."),
    "researcher": ("Researcher", "Separates facts from guesses and says how sure she is."),
    "agent": ("Doer", "Careful, and clear about what she can and cannot do."),
    "support": ("Support", "Listens first and gives advice only if you ask."),
}


_NOT_INSTALLED = "{} is not installed yet. Step 3 in README.md says how to get it."


def place_words(place: str) -> str:
    return "on the graphics card" if place == "graphics card" else "in main memory"


def mode_title(name: str) -> str:
    return _MODES[name][0] if name in _MODES else name.replace("_", " ").capitalize()


class PersonalityPage(Page):
    title = "Personality"
    about = (
        "Change how SAM talks. Her honesty, her care for you, and her safety rules are fixed and "
        "stay the same in every mode."
    )

    def build(self) -> None:
        self.heading("Mode")
        self._mode = self.listing()
        self._about_mode = self.note()
        self.buttons(("Add a mode of your own", self._add), ("Delete one", self._delete))
        self.add_settings("personality", skip=("modes.personality_mode",))
        self.heading("Reset")
        self.buttons(("Reset the personality", self._reset))

    def refresh(self) -> None:
        super().refresh()
        for child in self._mode.winfo_children():
            child.destroy()
        own = self.window.value("companion.custom_modes") or {}
        current = self.window.value("companion.custom_mode") or self.window.value(
            "modes.personality_mode"
        )
        options: Options = [(name, mode_title(name)) for name in (*_MODES, *own)]
        line = ttk.Frame(self._mode)
        line.pack(anchor="w", pady=self.theme.px(4))
        # Two rows of buttons are easier to compare than a closed list.
        for start in range(0, len(options), 4):
            row = ttk.Frame(line)
            row.pack(anchor="w", pady=self.theme.px(2))
            for name, text in options[start : start + 4]:
                button = ttk.Button(
                    row, text=text, command=partial(self._choose, name),
                    style="Main.TButton" if name == current else "TButton",
                )  # fmt: skip
                button.pack(side="left", padx=(0, self.theme.px(6)))
        manner = own.get(current, {}).get("manner", "") if current in own else ""
        self._about_mode.configure(text=manner or _MODES.get(str(current), ("", ""))[1])

    def _choose(self, name: str) -> None:
        if name in _MODES:
            self.window.save({"companion.custom_mode": None, "modes.personality_mode": name})
        else:
            self.window.save({"companion.custom_mode": name})

    def _add(self) -> None:
        found = self.ask_text(
            "A mode of your own",
            "Describe how SAM should talk, for example: Talk like a cheerful cricket commentator. "
            "It changes her tone only.",
            (("Name", ""), ("How SAM talks", "")), "Add", lines=4,
        )  # fmt: skip
        if found is None:
            return
        name = re.sub(r"[^a-z0-9]+", "_", found[0].casefold()).strip("_")
        manner = " ".join(found[1].split())
        own = dict(self.window.value("companion.custom_modes") or {})
        if name in own or name in _MODES:
            self.window.notice("There is already a mode with this name.")
            return
        self.window.save(
            {"companion.custom_modes": own | {name: {"manner": manner}},
             "companion.custom_mode": name}
        )  # fmt: skip

    def _delete(self) -> None:
        name = self.window.value("companion.custom_mode")
        if not name:
            self.window.notice("First choose the mode of your own that you want to delete.")
            return
        if self.window.ask("Delete this mode", f"Delete {mode_title(name)}?", "Delete"):
            own = dict(self.window.value("companion.custom_modes"))
            own.pop(name)
            self.window.save({"companion.custom_mode": None, "companion.custom_modes": own})

    def _reset(self) -> None:
        paths = [s.path for group in on_page("personality").values() for s in group]
        text = "Set the mode, the style, and the feelings back? Your own modes stay."
        if self.window.ask("Reset the personality", text, "Reset"):
            self.window.save_with(
                lambda yes: self.service.reset(*paths, "companion.custom_mode", confirmed=yes)
            )


class VoicePage(Page):
    title = "Voice"
    about = "SAM listens and speaks on this computer. No sound is saved or sent anywhere."

    def on_show(self) -> None:
        if not self._follow_installed():
            super().on_show()

    def on_return(self) -> None:
        self._follow_installed()

    def _follow_installed(self) -> bool:
        """Draw the page again if a voice or a model was added meanwhile."""
        if not self._built:
            return False
        if (self.service.voices(), self.service.hearing_models()) == self._installed:
            return False
        self._draw_again()
        return True

    def build(self) -> None:
        self._installed = (self.service.voices(), self.service.hearing_models())
        self._voices = self._installed[0]
        special: dict[str, Any] = {
            "voice.tts.voice": self._add_voice,
            "voice.stt.model": lambda s: self.add_setting(s, self._installed[1]),
            "voice.input_device": lambda s: self._devices(s, True),
            "voice.output_device": lambda s: self._devices(s, False),
        }
        self._found: list[Any] | None = None
        for group, settings in on_page("voice").items():
            self.heading(group)
            for setting in settings:
                special.get(setting.path, self.add_setting)(setting)
            if group == "SAM's voice":
                if not self._voices:
                    self.note(_NOT_INSTALLED.format("Her voice"))
                self.note("The pitch cannot be changed: this voice has no such control.")
                self.buttons(
                    ("Test the voice", self._test), ("Stop", self.service.stop_voice),
                )  # fmt: skip
            elif group == "Devices":
                self.buttons(("Look for devices again", self._look_for_devices))
        if not self._installed[1]:
            self.note(_NOT_INSTALLED.format("Speech recognition"))
        self.heading("What wakes SAM")
        self._phrases = self.listing()

    def _add_voice(self, setting: Any) -> None:
        options = self._voices or [(self._voice(), str(self._voice()[1]))]

        def save(value: Any) -> None:
            self.window.save({"voice.tts.backend": value[0], "voice.tts.voice": value[1]})

        self.add_setting(setting, options, save)
        show = self.shows.pop(setting.path)
        self._show_voice = lambda: show(self._voice())
        self._show_voice()

    def _voice(self) -> tuple[str, str]:
        value = self.window.value
        return str(value("voice.tts.backend")), str(value("voice.tts.voice"))

    def _devices(self, setting: Any, is_input: bool) -> None:
        if self._found is None:
            from sam.voice.audio import list_devices

            try:
                self._found = list_devices()
            except SamError as exc:
                self._found = []
                self.window.notice(str(exc))
        names = sorted({d.name for d in self._found if d.is_input is is_input})
        saved = self.window.value(setting.path)
        if saved and saved not in names:
            names.append(saved)
        options = [(None, "The one Windows uses"), *((name, name) for name in names)]
        self.add_setting(setting, options)

    def _look_for_devices(self) -> None:
        """The sound library lists devices only when it starts, so it is started anew."""
        self.window.run(self.service.renew_devices, lambda _r: self._draw_again(), lane="voice")

    def _draw_again(self) -> None:
        if not self.winfo_exists():
            return
        for child in self.body.winfo_children():
            child.destroy()
        self.shows.clear()
        self._built = False
        self.on_show()

    def refresh(self) -> None:
        super().refresh()
        self._show_voice()
        for child in self._phrases.winfo_children():
            child.destroy()
        px = self.theme.px
        for phrase in self.service.wake_phrases():
            line = ttk.Frame(self._phrases)
            line.pack(fill="x", pady=px(6))
            place = ttk.Frame(line)
            place.pack(side="right")
            switch(place, bool(phrase["enabled"]), partial(self._phrase, str(phrase["name"])))
            ttk.Label(line, text=str(phrase["say"])).pack(anchor="w")
            if about := phrase["problem"] or phrase["note"]:
                words = ttk.Label(line, text=str(about), style="Quiet.TLabel")
                words.pack(anchor="w", fill="x")
                wrap(words)

    def _phrase(self, name: str, on: bool) -> None:
        self.window.run(
            lambda: self.service.set_wake_phrase(name, on), lane="settings",
            failed=self.window.refresh,
        )

    def _test(self) -> None:
        self.window.notice("SAM says a test sentence. The first time takes a few seconds.")
        self.window.run(self.service.test_voice, lane="voice")


class AvatarPage(Page):
    title = "Avatar"
    about = "Samriddhi on your desktop. Drag her with the mouse, or right-click her for a menu."

    def build(self) -> None:
        self.add_settings("avatar")
        self.heading("Place and expressions")
        self.note(
            "Expressions follow the conversation: ten faces, from calm to excited. How strong they "
            "are is set above."
        )
        self.buttons(
            ("Show or hide now", lambda: self.window.run(self.service.show_avatar)),
            ("Back to the usual place", lambda: self.window.save({"avatar.position": None})),
        )


class ModelsPage(Page):
    title = "AI models"
    about = "Models run on this computer. SAM loads one when it is needed and frees it afterwards."

    def build(self) -> None:
        self.heading("On this computer")
        self._list = self.listing()
        ttk.Label(self._list, text="Looking for models", style="Quiet.TLabel").pack(anchor="w")
        self._order = self.listing()
        self.note(
            "SAM never downloads a model by itself. You can put other models in the GGUF format "
            "into the folder data\\models\\chat."
        )
        self.buttons(("Look again", self.refresh))
        self.heading("An AI server of your own")
        self.note("For a program on this computer such as Ollama. SAM only uses it, never ends it.")
        self._server = self.note()
        self.buttons(("Use a server", self._add_server), ("Stop using it", self._no_server))
        self.add_settings("models")

    def refresh(self) -> None:
        super().refresh()
        server = self.window.value("conversation.own_server")
        self._server.configure(
            text=f"In use: {server['model']} at {server['url']}" if server else "None is used."
        )
        self._show_order()
        self.window.run(lambda: self.service.models.states(full=True), self._show, lane="models")

    def _show_order(self) -> None:
        for child in self._order.winfo_children():
            child.destroy()
        place = ttk.Frame(self._order)
        ttk.Label(self._order, text="AI model for conversations").pack(
            side="left", pady=self.theme.px(8)
        )
        place.pack(side="right")
        models = list(self.window.value("conversation.models"))
        options = self.service.chat_models() or [(name, name) for name in models]

        def save(name: str) -> None:
            self.window.save({"conversation.models": [name, *(m for m in models if m != name)]})

        choice(place, self.theme, models[0] if models else "", options, save)

    def _show(self, states: list[ModelState]) -> None:
        if not self._list.winfo_exists():
            return
        for child in self._list.winfo_children():
            child.destroy()
        px = self.theme.px
        for state in states:
            line = ttk.Frame(self._list)
            line.pack(fill="x", pady=px(7))
            if state.can_load:
                word, job = ("Free it", self.service.models.unload) if state.loaded else (
                    "Load now", self.service.models.load)  # fmt: skip
                button = ttk.Button(line, text=word, command=partial(self._do, job, state))
                button.pack(side="right")
                if state.in_use or (state.problem and not state.loaded):
                    button.state(["disabled"])
            ttk.Label(line, text=state.name).pack(anchor="w")
            words = ttk.Label(line, text=_about(state), style="Quiet.TLabel", justify="left")
            words.pack(anchor="w", fill="x")
            wrap(words)

    def _do(self, job: Any, state: ModelState) -> None:
        self.window.notice(f"{state.name}: one moment.")

        def done(_result: Any) -> None:
            self.window.notice(f"{state.name}: done.")
            self.window.refresh()  # This page may have been drawn again, in other colors.

        self.window.run(
            lambda: job(state.model_id), done, lane="models", failed=self.window.refresh
        )

    def _add_server(self) -> None:
        found = self.ask_text(
            "An AI server of your own",
            "Only a server on this computer can be used. Your conversations then go to it.",
            (("Address", "http://127.0.0.1:11434"), ("Name of the model", "")), "Use it",
        )  # fmt: skip
        if found is not None:
            self.window.save({"conversation.own_server": {"url": found[0], "model": found[1]}})

    def _no_server(self) -> None:
        self.window.save({"conversation.own_server": None})


def _about(state: ModelState) -> str:
    if state.loaded:
        words = f"Loaded {place_words(state.place)}."
        if state.in_use:
            words += " In use right now."
    elif state.problem:
        words = f"Cannot be used: {state.problem}"
    else:
        words = "Not loaded."
    needs = f" Needs about {state.needs_mb / 1024:.1f} GB." if state.needs_mb else ""
    return f"{state.job[0].upper()}{state.job[1:]}. {words}{needs}"


# The modules in plain words, the most visible ones first.
_FEATURES = {
    "conversation": ("Conversation", "Answers with the AI model on this computer."),
    "voice": ("Voice", "Listens to you and speaks. The microphone opens only when you ask."),
    "avatar": ("Avatar", "Samriddhi's figure on the desktop."),
    "memory": ("Memory", "Encrypted notes that you agreed to."),
    "pc_control": ("PC control", "Works with apps and files that you allowed."),
    "personality": ("Personality", "Who SAM is. It cannot be changed, only checked."),
    "resources": ("Resource monitor", "Reads memory and processor use when it is needed."),
    "diagnostics": ("Self-check", "Checks SAM's own settings and parts."),
}


def feature_name(module: dict[str, Any]) -> str:
    return _FEATURES.get(str(module["module_id"]), (str(module["name"]), ""))[0]


class FeaturesPage(Page):
    title = "Features"
    about = "Parts of SAM that you can switch off. A part that is off is not started at all."

    def build(self) -> None:
        self._list = self.listing()

    def refresh(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        px = self.theme.px
        order = list(_FEATURES)
        modules = sorted(
            self.service.modules(),
            key=lambda m: order.index(m["module_id"]) if m["module_id"] in order else len(order),
        )
        names = {str(m["module_id"]): feature_name(m) for m in modules}
        for module in modules:
            line = ttk.Frame(self._list)
            line.pack(fill="x", pady=px(9))
            place = ttk.Frame(line)
            place.pack(side="right", padx=(px(20), 0))
            switch(
                place, bool(module["enabled"]), partial(self._switch, str(module["module_id"]))
            )
            ttk.Label(line, text=feature_name(module)).pack(anchor="w")
            about = _FEATURES.get(str(module["module_id"]), ("", ""))[1]
            details = [about or str(module["description"])]
            if needs := [names.get(d["module_id"], d["module_id"]) for d in module["dependencies"]]:
                details.append(f"Needs: {', '.join(needs)}.")
            if used := [names.get(n, n) for n in module["needed_by"]]:
                details.append(f"Used by: {', '.join(used)}.")
            words = ttk.Label(line, text=" ".join(details), style="Quiet.TLabel", justify="left")
            words.pack(anchor="w", fill="x")
            wrap(words)
            if module["enabled"] and module["last_error"]:
                why = f"{module['last_error']} {module['recovery_hint'] or ''}".strip()
                problem = ttk.Label(line, text=why, style="Danger.TLabel", justify="left")
                problem.pack(anchor="w", fill="x")
                wrap(problem)
            ttk.Frame(self._list, style="Line.TFrame", height=1).pack(fill="x")

    def _switch(self, module_id: str, on: bool) -> None:
        self.window.save_with(lambda yes: self.service.switch_module(module_id, on, confirmed=yes))
