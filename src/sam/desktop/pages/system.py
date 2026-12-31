"""This program itself: its window, its settings file, updates, and its health."""

from __future__ import annotations

import os
import webbrowser
from datetime import datetime
from functools import partial
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

import sam
from sam.desktop import install, update
from sam.desktop.health import report
from sam.desktop.pages.base import Page
from sam.desktop.widgets import switch


class SystemPage(Page):
    title = "System"

    def build(self) -> None:
        self._home = self.service.app.paths.root
        self._release: update.Release | None = None
        self.add_settings("system")

        self.heading("Opening SAM")
        place = self.row("Open SAM when I sign in to Windows", "She opens minimized.")
        self._login = switch(place, False, self._set_login)[1]
        self._installed = self.note()
        self.buttons(("Make the desktop and Start menu icons", self._install))

        self.heading("Version and updates")
        self._version = self.note()
        self._look, self._get, self._page_button = self.buttons(
            ("Check for updates", self._check), ("Update now", self._update),
            ("Read what is new", self._read_page),
        )  # fmt: skip
        self._get.state(["disabled"])
        self._page_button.state(["disabled"])
        self._back = self.buttons(("Go back to the version before", self._go_back))[0]

        self.heading("Settings")
        self.note("Every change is saved at once, and the version before is kept as a backup.")
        self.buttons(
            ("Save to a file", self._export), ("Load from a file", self._import),
            ("Use a backup", self._restore), ("Reset everything", self._reset),
        )  # fmt: skip

        self.heading("Help with problems")
        self.note("A report has versions, states, and the end of the log. It stays on this PC.")
        self.buttons(
            ("Make a report", self._report), ("Check SAM now", self._diagnose),
            ("Open SAM's folder", self._open_folder),
        )  # fmt: skip
        self._health = self.note()

    def refresh(self) -> None:
        super().refresh()
        self.window.run(lambda: install.status(self._home), self._show_install, lane="look")
        previous = update.can_go_back(self._home)
        self._back.configure(
            text=f"Go back to version {previous}" if previous else "Go back to the version before"
        )
        self._back.state(["!disabled" if previous else "disabled"])
        if self._release is None:
            self._version.configure(text=f"You have version {sam.__version__}.")

    def _show_install(self, found: dict[str, Any]) -> None:
        if not self.winfo_exists():
            return
        self._login(found["opens_at_login"])
        names = {"desktop": "on the desktop", "start_menu": "in the Start menu"}
        there = [names[n] for n, on in found["shortcuts"].items() if on]
        words = f"SAM is {' and '.join(there)}." if there else "SAM has no icon in Windows yet."
        if found["failed_version"]:
            words += (
                f" Version {found['failed_version']} did not start, so SAM went back by herself."
            )
        self._installed.configure(text=words)

    def _set_login(self, on: bool) -> None:
        self.window.run(
            lambda: install.set_login(self._home, on), lambda _r: self.window.refresh(),
            failed=self.window.refresh,
        )  # fmt: skip

    def _install(self) -> None:
        def done(_result: Any) -> None:
            self.window.notice("SAM is now on the desktop and in the Start menu.")
            self.window.refresh()

        self.window.run(lambda: install.install(self._home), done)

    # Updates: each step only after a button

    def _check(self) -> None:
        text = (
            "SAM asks github.com for the newest version. GitHub sees your internet address, as "
            "with any website. Nothing about you is sent."
        )
        if self.window.ask("Check for updates", text, "Check"):
            self._look.state(["disabled"])
            self.window.run(
                update.look, self._found, failed=partial(self._allow, self._look)
            )

    def _allow(self, button: ttk.Button) -> None:
        if button.winfo_exists():  # The page may be a new one, in other colors.
            button.state(["!disabled"])

    def _found(self, release: update.Release) -> None:
        if not self.winfo_exists():
            return
        self._release = release
        self._look.state(["!disabled"])
        self._page_button.state(["!disabled"])
        if not release.is_newer:
            self._version.configure(text=f"Version {sam.__version__} is the newest.")
        elif not release.url:
            self._version.configure(
                text=f"Version {release.version} is there, but only as a download on its page."
            )
        else:
            self._version.configure(
                text=f"Version {release.version} is there ({release.size / 2**20:.1f} MB). You "
                f"have {sam.__version__}."
            )
            self._get.state(["!disabled"])

    def _update(self) -> None:
        release = self._release
        if release is None:
            return
        text = (
            f"SAM downloads version {release.version} from GitHub, checks it, saves a copy of your "
            "settings and notes, and starts anew. You can go back to the version you have now."
        )
        if not self.window.ask("Update SAM", text, "Update"):
            return
        self._get.state(["disabled"])
        self.window.notice("Downloading and checking the new version.")

        def work() -> str:
            return update.use_package(update.download(release, self._home), self._home)

        self.window.run(
            work, lambda _v: self.window.start_again(),
            failed=partial(self._allow, self._get),
        )  # fmt: skip

    def _read_page(self) -> None:
        if self._release is not None:
            webbrowser.open(self._release.page)

    def _go_back(self) -> None:
        previous = update.can_go_back(self._home)
        text = f"SAM starts anew with version {previous}. Your notes stay as they are."
        if self.window.ask("Go back", text, "Go back"):
            self.window.notice("Trying the earlier version.")
            self.window.run(
                lambda: update.go_back(self._home), lambda _v: self.window.start_again()
            )

    # Settings

    def _export(self) -> None:
        text = (
            "The file has how SAM talks, sounds, and looks. Permissions, folders, apps, devices, "
            "notes, keys, and which features are on are not in it."
        )
        if not self.window.ask("Save the settings", text, "Choose a place"):
            return
        path = filedialog.asksaveasfilename(
            parent=self.window.tk, title="Save the settings", initialfile="sam-settings.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
        )  # fmt: skip
        if path:
            self.window.run(
                lambda: self.service.settings.export(Path(path)),
                lambda _r: self.window.notice("The settings are saved."),
            )

    def _import(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.window.tk, title="Load settings", filetypes=[("JSON", "*.json")]
        )
        if path:
            self.window.save_with(
                lambda yes: self.service.import_settings(Path(path), confirmed=yes),
                lambda: self.window.notice(
                    "The settings are loaded. Permissions for this PC are never taken from a file."
                ),
            )

    def _restore(self) -> None:
        backups = self.service.settings.backups()
        if not backups:
            self.window.notice("There is no backup yet.")
            return
        box, body = self.window.dialog("Use a backup")
        names = [_when(moment) for _, moment in backups]
        ttk.Label(body, text="Settings as they were on").pack(anchor="w")
        field = ttk.Combobox(body, values=names, state="readonly", width=34)
        field.current(0)
        field.pack(anchor="w", pady=self.theme.px(6))

        def agree() -> None:
            backup = backups[field.current()][0]
            box.destroy()
            self.window.save_with(
                lambda yes: self.service.restore_settings(backup, confirmed=yes),
                partial(self.window.notice, "The settings from the backup are in use."),
            )

        self.window.dialog_buttons(box, body, "Use it", agree)
        self.window.wait(box)

    def _reset(self) -> None:
        text = (
            "Set everything back to how SAM was at first? Permissions, allowed folders, and modes "
            "of your own go as well. Notes stay, and a backup is kept."
        )
        if self.window.ask("Reset everything", text, "Reset everything", danger=True):
            self.window.save_with(
                lambda yes: self.service.reset(confirmed=yes),
                partial(self.window.notice, "All settings are reset."),
            )

    # Problems

    def _report(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.window.tk, title="Save the report", initialfile="sam-report.txt",
            defaultextension=".txt", filetypes=[("Text", "*.txt")],
        )  # fmt: skip
        if path:
            self.window.run(
                lambda: Path(path).write_text(report(self.service.app), encoding="utf-8"),
                lambda _r: self.window.notice("The report is saved. Read it before you share it."),
            )

    def _diagnose(self) -> None:
        def show(found: dict[str, Any]) -> None:
            if not self.winfo_exists():
                return
            health = found["health"]
            bad = [str(m["name"]) for m in found["modules"]
                   if m["enabled"] and m["status"] in ("error", "blocked_dependency")]  # fmt: skip
            words = "Everything works." if health["ok"] and not bad else (
                f"Not working: {', '.join(bad) or 'see the report'}.")  # fmt: skip
            warnings = [str(w) for w in health.get("warnings", [])]
            self._health.configure(text=" ".join([words, *warnings]))

        self.window.run(self.service.app.diagnose, show)

    def _open_folder(self) -> None:
        os.startfile(self._home)  # noqa: S606  # nosec B606  # The Explorer, for the user.


def _when(moment: datetime) -> str:
    return moment.astimezone().strftime("%d %b %Y, %H:%M:%S")
