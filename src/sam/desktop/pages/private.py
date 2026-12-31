"""What SAM remembers, and what she may do."""

from __future__ import annotations

from datetime import datetime
from functools import partial
from tkinter import filedialog, ttk
from typing import Any

from sam.desktop.pages.base import Page, table
from sam.desktop.widgets import choice, control, switch
from sam.memory.models import MemoryRecord
from sam.memory.wipe import WIPE_LIVE_CONFIRMATION_PHRASE
from sam.pc_control.policy import AREAS
from sam.settings.catalog import Kind, Setting

_AREA_NAMES = {
    "system": "Look at the computer", "apps": "Apps", "files": "Files",
    "documents": "Documents", "browser": "Websites", "development": "Programming tools",
    "terminal": "Commands", "settings": "Windows settings", "screen": "See the screen",
    "input": "Click and type", "camera": "Camera", "phone": "Phone", "home": "Smart home",
}  # fmt: skip
_ACCESS_NAMES = {"read": "Only read", "write": "Read and change", "run": "Change and run"}
_STATES = {
    "off": "Memory is turned off. Turn it on under Features.",
    "incognito": "Incognito is on: SAM neither reads nor writes her memory.",
    "not_set_up": "SAM has no memory yet. When you set it up, notes are encrypted with your "
    "Windows account and stay on this computer.",
    "needs_help": "An earlier change of the memory did not finish. SAM leaves everything as it "
    "is, so that no note gets lost. In README.md, the part about problems says what to do.",
    "incomplete": "A file of the memory is missing, so SAM cannot open your notes. If you have a "
    "backup, bring it back. In README.md, the part about problems says how.",
    "ready": "",
}


def when(text: Any) -> str:
    """A saved time in the time zone of the user."""
    try:
        return datetime.fromisoformat(str(text)).astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError:
        return ""


class MemoryPage(Page):
    title = "Memory"
    about = (
        "SAM saves a note only after you agree. Notes are encrypted and never leave this computer."
    )

    def build(self) -> None:
        self.add_settings("memory")
        self.heading("Your notes")
        self._state = self.note()
        self._set_up = self.buttons(("Set up the memory", self._create), main=True)[0]
        self._tree = table(self.body, self.window, (("time", "Saved", 150), ("text", "Note", 500)))
        self._tree.bind("<Double-1>", lambda _e: self._edit())
        self._tree.bind("<Return>", lambda _e: self._edit())
        self._tree.bind("<Delete>", lambda _e: self._delete())
        self._work = [
            *self.buttons(
                ("Add a note", self._add), ("Change it", self._edit), ("Delete it", self._delete)
            ),
            *self.buttons(
                ("Save all as a file", self._export), ("Delete the whole memory", self._wipe)
            ),
        ]
        self._notes: dict[str, MemoryRecord] = {}

    def on_hide(self) -> None:
        """Do not keep readable notes on the screen or in memory."""
        if self._built:
            self._clear()

    def _clear(self) -> None:
        self._tree.delete(*self._tree.get_children())
        self._notes = {}

    def refresh(self) -> None:
        super().refresh()
        state = self.service.memory_state()
        self._state.configure(text=_STATES[state])
        if state == "not_set_up":
            self._set_up.state(["!disabled"])
            self._set_up.pack()
        else:
            self._set_up.pack_forget()
        for button in self._work:
            button.state(["!disabled" if state == "ready" else "disabled"])
        if state == "ready":
            self.window.run(self.service.notes, self._show, lane="memory")
        else:
            self._clear()

    def _show(self, found: tuple[list[MemoryRecord], int]) -> None:
        if self.window.shown != "memory" or not self.winfo_exists():
            return
        records, unreadable = found
        self._clear()
        for record in records:
            self._notes[record.memory_id] = record
            text = " ".join(record.payload.text.split())
            row = (when(record.updated_at), text)
            self._tree.insert("", "end", iid=record.memory_id, values=row)
        words = f"{len(records)} notes." if len(records) != 1 else "One note."
        if not records:
            words = "Nothing is saved yet. Add a note, or tell SAM: remember that I like chai."
        if unreadable:
            words += f" {unreadable} more cannot be read."
        self._state.configure(text=words)

    def _chosen(self) -> MemoryRecord | None:
        chosen = self._tree.selection()
        if not chosen:
            self.window.notice("First choose a note in the list.")
            return None
        return self._notes.get(chosen[0])

    def _job(self, work: Any, words: str, failed: Any = None) -> None:
        def done(_result: Any) -> None:
            self.window.notice(words)
            self.window.refresh()

        self.window.run(work, done, lane="memory", failed=failed)

    def _create(self) -> None:
        self._set_up.state(["disabled"])  # A second press would only find it done.
        self._job(self.service.set_up_memory, "The memory is ready.", failed=self.window.refresh)

    def _add(self) -> None:
        about = "SAM can use it in conversations. Passwords and card numbers are refused."
        found = self.ask_text("Add a note", about, (("Note", ""),), "Save", lines=4)
        if found and found[0]:
            self._job(partial(self.service.add_note, found[0]), "The note is saved.")

    def _edit(self) -> None:
        if (note := self._chosen()) is None:
            return
        found = self.ask_text(
            "Change a note", "", (("Note", note.payload.text),), "Save", lines=5
        )
        if found and found[0] and found[0] != note.payload.text:
            self._job(partial(self.service.edit_note, note, found[0]), "The note is changed.")

    def _delete(self) -> None:
        if (note := self._chosen()) is None:
            return
        text = f"Delete this note for good?\n\n{note.payload.text[:300]}"
        if self.service.has_update_copies():
            text += (
                "\n\nThe encrypted copies that SAM made before updates still have it. The newest "
                "three are kept."
            )
        if self.window.ask("Delete a note", text, "Delete", danger=True):
            self._job(partial(self.service.delete_note, note.memory_id), "The note is deleted.")

    def _export(self) -> None:
        text = (
            "The file will not be encrypted: everybody who can open it can read your notes. "
            "Go on?"
        )
        if not self.window.ask("Save all notes as a file", text, "Choose a place"):
            return
        path = filedialog.asksaveasfilename(
            parent=self.window.tk, title="Save all notes", initialfile="sam-notes.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
        )  # fmt: skip
        if path:
            from pathlib import Path

            self._job(partial(self.service.export_notes, Path(path)), "The notes are saved.")

    def _wipe(self) -> None:
        found = self.ask_text(
            "Delete the whole memory",
            "This deletes every note, the key that opens them, and the copies that SAM made before "
            "updates. It cannot be undone. Encrypted backups that you made yourself stay. To go "
            f"on, type: {WIPE_LIVE_CONFIRMATION_PHRASE}",
            (("Your confirmation", ""),), "Delete everything", danger=True,
        )  # fmt: skip
        if found is not None:
            self._job(
                partial(self.service.delete_all_notes, found[0]), "The whole memory is deleted."
            )


class PermissionsPage(Page):
    title = "Permissions"
    about = "What SAM may do on this PC. Without your permission she does nothing."

    def build(self) -> None:
        self.heading("Microphone and camera")
        self._devices = self.note()
        self.buttons(("Turn the microphone off now", self._quiet))
        self._network = self.note()

        self.heading("PC control")
        self._switch("pc.enabled", "Let SAM work on this PC",
                     "Off: none of the permissions below counts.")  # fmt: skip
        for area, text in AREAS.items():
            self._switch(f"pc.permissions.{area}", _AREA_NAMES[area], f"SAM may {text}.")

        self.heading("When SAM asks you")
        self._choice(
            "pc.confirm", "Ask before", "Deleting, sending, and the like always need your yes.",
            (("changes", "Every change"), ("everything", "Everything")),
        )  # fmt: skip
        self._choice(
            "pc.open_apps", "Open apps",
            "Any app: SAM opens what anybody asks for near the microphone, without a question.",
            (("listed", "Only listed ones"), ("any", "Any app")),
        )  # fmt: skip
        yes = Setting("pc.approval_seconds", "", "", "Your yes counts for",
                      "Afterwards SAM asks again.", Kind.NUMBER, low=30, high=600, step=30,
                      unit=" s")  # fmt: skip
        place = self.row(yes.label, yes.help)
        self.shows[yes.path] = control(
            place, self.theme, yes, self.window.value(yes.path),
            lambda value: self.window.save({yes.path: value}),
        )  # fmt: skip

        self.heading("Folders")
        self._folders = self.listing()
        self.buttons(
            ("Allow reading", partial(self._add_folder, "read")),
            ("Allow changes", partial(self._add_folder, "write")),
            ("Allow running tests", partial(self._add_folder, "run")),
        )
        self.heading("Apps")
        self._apps = self.listing()
        self.buttons(("Add an app", partial(self._add_name, "apps")))
        self.heading("Websites")
        self._sites = self.listing()
        self.buttons(("Add a website", partial(self._add_name, "sites")))
        self.heading("Phones")
        self._phones = self.listing()
        self.buttons(("Pair the connected phone", self._add_phone))
        self.heading("Smart home")
        self._home = self.note()
        self._home_devices = self.listing()
        self.buttons(
            ("Connect Home Assistant", self._connect_home), ("Add a device", self._add_device),
            ("Disconnect", self._no_home),
        )  # fmt: skip

        self.heading("What SAM did")
        self._log_state = self.note()
        self._log = table(
            self.body, self.window,
            (("time", "Time", 140), ("event", "Result", 110), ("what", "What", 420)), rows=9,
        )  # fmt: skip
        self.buttons(("Read again", self._read_log))
        self.heading("Take everything back")
        self.note("Removes every permission, folder, app, website, phone, and smart-home device.")
        button = self.buttons(("Forbid everything", self._forbid))[0]
        button.configure(style="Danger.TButton")

    def _switch(self, path: str, label: str, about: str) -> None:
        place = self.row(label, about)
        self.shows[path] = switch(place, False, lambda on: self.window.save({path: on}))[1]

    def _choice(self, path: str, label: str, about: str, options: Any) -> None:
        place = self.row(label, about)
        self.shows[path] = choice(
            place, self.theme, "", options, lambda value: self.window.save({path: value})
        )

    def refresh(self) -> None:
        super().refresh()
        value, window = self.window.value, self.window
        self._show_devices()
        online = value("modes.network_mode") != "offline"
        server = value("conversation.own_server")
        words = "Internet: SAM may open the websites you allowed." if online else (
            "Internet: SAM does not use it. ")  # fmt: skip
        words += " SAM checks for updates only when you press the button on the System page."
        if server:
            words += f" Conversations go to the program at {server['url']} on this computer."
        self._network.configure(text=" ".join(words.split()))
        self.fill(
            self._folders,
            [(f["path"], _ACCESS_NAMES[f["access"]], f["path"]) for f in value("pc.folders")],
            "Remove", lambda path: window.save(self.service.without_folder(path)),
            "No folder is allowed.",
        )  # fmt: skip
        for kind, frame, empty in (
            ("apps", self._apps, "No app is on the list."),
            ("sites", self._sites, "No website is allowed."),
        ):
            self.fill(
                frame, [(name, "", name) for name in value(f"pc.{kind}")], "Remove",
                lambda name, kind=kind: window.save(self.service.without_name(kind, name)), empty,
            )  # fmt: skip
        self.fill(
            self._phones, [(n, "Android, over USB", s) for s, n in value("pc.phones").items()],
            "Remove", lambda serial: window.save(self.service.without_phone(serial)),
            "No phone is paired. Turn on USB debugging on the phone and connect it with a cable.",
        )  # fmt: skip
        home = value("pc.home")
        self._home.configure(
            text=f"Connected to {home['address']}." if home["address"] else "Not connected."
        )
        self.fill(
            self._home_devices, [(n, d, d) for d, n in home["devices"].items()], "Remove",
            lambda device: window.save(self.service.without_device(device)), "",
        )  # fmt: skip
        self._read_log()

    def on_tick(self) -> None:
        self._show_devices()

    def _show_devices(self) -> None:
        microphone = "on" if self.service.microphone_on else "off"
        camera = "only after your typed yes, each time" if (
            self.window.value("pc.enabled") and self.window.value("pc.permissions.camera")
        ) else "forbidden"  # fmt: skip
        text = (
            f"The microphone is {microphone}. The camera is {camera}. A yellow line at the top of "
            "this window shows whenever SAM hears or sees something."
        )
        if self._devices.cget("text") != text:
            self._devices.configure(text=text)

    def _quiet(self) -> None:
        self.window.run(
            self.service.stop_listening, lambda _r: self.window.notice("The microphone is off."),
            lane="voice",
        )  # fmt: skip

    def _add_folder(self, access: str) -> None:
        path = filedialog.askdirectory(parent=self.window.tk, title="Choose a folder")
        if path:
            self._save_found(lambda: self.service.with_folder(path, access))

    def _save_found(self, find: Any) -> None:
        """Check something slow first, then save the change that comes out."""
        self.window.run(find, self.window.save)

    def _add_name(self, kind: str) -> None:
        title, about, label = (
            ("Add an app", "Write its name as in the Start menu.", "Name")
            if kind == "apps"
            else ("Add a website", "For example wikipedia.org. Its parts are allowed too.", "Site")
        )
        found = self.ask_text(title, about, ((label, ""),), "Add")
        if found and found[0]:
            self._save_found(lambda: self.service.with_name(kind, found[0]))

    def _add_phone(self) -> None:
        self.window.notice("Looking for the phone.")
        self._save_found(self.service.new_phone)

    def _connect_home(self) -> None:
        found = self.ask_text(
            "Connect Home Assistant",
            "The server must be in your home network. You make the access key in Home Assistant, "
            "in your profile under Security. SAM keeps it encrypted and never shows it.",
            (("Address", "http://homeassistant.local:8123"), ("Access key", "")), "Connect",
            secret="Access key",  # noqa: S106  # nosec B106  # The label of the field.
        )  # fmt: skip
        if found and all(found):
            self._save_found(lambda: self.service.connect_home(*found))

    def _add_device(self) -> None:
        self.window.run(self.service.home_choices, self._choose_device)

    def _choose_device(self, devices: list[tuple[str, str]]) -> None:
        if not devices:
            self.window.notice("There is no other device that SAM can work with.")
            return
        box, body = self.window.dialog("Add a device")
        names = [f"{name or device} ({device})" for device, name in devices]
        field = ttk.Combobox(body, values=names, state="readonly", width=48)
        field.current(0)
        field.pack()

        def agree() -> None:
            device = devices[field.current()][0]
            box.destroy()
            self._save_found(lambda: self.service.with_device(device))

        self.window.dialog_buttons(box, body, "Add", agree)
        self.window.wait(box)

    def _no_home(self) -> None:
        text = "Forget the server, its access key, and its devices?"
        if self.window.ask("Disconnect the smart home", text, "Disconnect"):
            self.window.run(self.service.disconnect_home, self.window.save)

    def _read_log(self) -> None:
        self.window.run(self.service.history, self._show_log, lane="look")

    def _show_log(self, found: tuple[list[dict[str, Any]], str | None]) -> None:
        if not self.winfo_exists():
            return
        entries, problem = found
        self._log.delete(*self._log.get_children())
        for entry in entries:
            what = str(entry.get("description") or entry.get("action") or "")
            if entry.get("target"):
                what += f": {entry['target']}"
            event = str(entry.get("event", "")).replace("_", " ")
            self._log.insert("", "end", values=(when(entry.get("time")), event, what))
        text = f"Warning: {problem}" if problem else (
            "SAM has done nothing on this PC so far." if not entries
            else "The newest first. Each line is chained to the one before, so a change from "
            "outside is noticed.")  # fmt: skip
        self._log_state.configure(text=text, style="Danger.TLabel" if problem else "Quiet.TLabel")

    def _forbid(self) -> None:
        text = "Remove every permission and every folder, app, website, phone, and device?"
        if self.window.ask("Forbid everything", text, "Forbid everything", danger=True):
            self.window.run(
                self.service.forbid_everything,
                lambda _r: self.window.notice("SAM may do nothing on this PC any more."),
                lane="settings",
            )
