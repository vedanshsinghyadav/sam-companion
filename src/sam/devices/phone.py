"""An Android phone over ADB, the official tool of Google that the user installs.

There is no SAM app for Android, and no way around the phone's own security. The phone asks its
owner whether this computer may connect. SAM asks a second time: she only uses phones that the
user paired with `sam phone pair`. She knows five fixed jobs and has no way to send others.
"""

from __future__ import annotations

import os
import re
import shlex
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import psutil

from sam.pc_control.errors import BlockedError, NotAllowedError, PCControlError
from sam.pc_control.files import Journal, digest, file, resolve, stamp, undo_hint
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.policy import Policy, is_sensitive
from sam.pc_control.process import find_program, run_program

SERIAL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{3,79}\Z")
INBOX = "/sdcard/Download"
MAX_FILE = 500_000_000
_NAME_RE = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,150}\Z")


@dataclass(frozen=True, slots=True)
class Phone:
    serial: str
    state: str  # "device" is connected; "unauthorized" waits for a yes on the phone.
    model: str = ""


class PhoneLink(Protocol):
    """What SAM needs from a connection. A future SAM app for Android could be another one."""

    def problem(self) -> str | None: ...

    def phones(self, ctx: Context) -> list[Phone]: ...

    def status(self, ctx: Context, serial: str) -> dict[str, Any]: ...

    def send(self, ctx: Context, serial: str, source: Path, name: str) -> None: ...

    def fetch(self, ctx: Context, serial: str, name: str, target: Path) -> None: ...

    def checksum(self, ctx: Context, serial: str, name: str) -> str: ...

    def notify(self, ctx: Context, serial: str, title: str, text: str) -> None: ...

    def close(self) -> None: ...


class AdbLink:
    """Runs `adb` for one job at a time. Nothing keeps listening to the phone."""

    def __init__(self, command: Sequence[str] = ()) -> None:
        self._command = list(command)
        self._started_adb = False

    def close(self) -> None:
        """End ADB's own background service, if it runs only because of SAM."""
        if self._started_adb:
            self._started_adb = False
            with suppress(PCControlError, OSError):
                run_program(Context(Policy(), Path.cwd()), [*self._program(), "kill-server"],
                            Path(self._program()[0]).parent, 5)  # fmt: skip

    def _program(self) -> list[str]:
        if self._command:
            return self._command
        sdk = Path(os.environ.get("LOCALAPPDATA", "C:\\"), "Android", "Sdk", "platform-tools")
        found = sdk / "adb.exe" if (sdk / "adb.exe").is_file() else find_program("adb")
        return [str(found)] if found else []

    def problem(self) -> str | None:
        if self._program():
            return None
        return (
            "I need ADB for a phone, and it is not installed. It is part of the 'SDK Platform "
            "Tools' on developer.android.com."
        )

    def _run(
        self, ctx: Context, *arguments: str, seconds: float = 20.0, typed: str = ""
    ) -> str:
        if problem := self.problem():
            raise PCControlError(problem)
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        if not self._started_adb:
            names = (str(p.info["name"]).casefold() for p in psutil.process_iter(["name"]))
            self._started_adb = "adb.exe" not in names
        command = [*self._program(), *arguments]
        done = run_program(ctx, command, ctx.data_dir, seconds, typed=typed)
        if done.code is None:
            raise PCControlError("The phone did not answer in time.")
        if done.code:
            raise PCControlError(_explain(done.output))
        return done.output

    def _shell(self, ctx: Context, serial: str, *words: str) -> str:
        # The phone puts the words together to one line, so each one is quoted.
        return self._run(ctx, "-s", serial, "shell", shlex.join(words))

    def phones(self, ctx: Context) -> list[Phone]:
        found = []
        for line in self._run(ctx, "devices", "-l").splitlines():
            words = line.split()
            if len(words) < 2 or not SERIAL_RE.match(words[0]) or line.startswith(("*", "List")):
                continue
            model = next((w[6:] for w in words if w.startswith("model:")), "")
            found.append(Phone(words[0], words[1], model.replace("_", " ")[:60]))
        return found

    def status(self, ctx: Context, serial: str) -> dict[str, Any]:
        text = self._shell(ctx, serial, "dumpsys", "battery")
        values = dict(
            (part.strip() for part in line.split(":", 1)) for line in text.splitlines()
            if line.count(":") == 1
        )  # fmt: skip
        level = values.get("level", "")
        version = self._shell(ctx, serial, "getprop", "ro.build.version.release").strip()
        charging = [values.get(f"{way} powered") for way in ("AC", "USB", "Wireless")]
        return {
            "battery_percent": int(level) if level.isdecimal() else None,
            "charging": "true" in charging,
            "android": version[:20] if re.fullmatch(r"[\w.]{1,20}", version) else "unknown",
        }

    def send(self, ctx: Context, serial: str, source: Path, name: str) -> None:
        self._run(ctx, "-s", serial, "push", str(source), f"{INBOX}/{name}", seconds=600)

    def fetch(self, ctx: Context, serial: str, name: str, target: Path) -> None:
        self._run(ctx, "-s", serial, "pull", f"{INBOX}/{name}", str(target), seconds=600)

    def checksum(self, ctx: Context, serial: str, name: str) -> str:
        """The SHA-256 of a file in Downloads, or "" if there is none."""
        try:
            answer = self._shell(ctx, serial, "sha256sum", f"{INBOX}/{name}")
        except PCControlError as exc:
            if "not there" in str(exc):
                return ""
            raise
        return match[0] if (match := re.match(r"[0-9a-f]{64}(?=\s)", answer)) else ""

    def notify(self, ctx: Context, serial: str, title: str, text: str) -> None:
        words = ("cmd", "notification", "post", "-S", "bigtext", "-t", title,
                 f"sam-{int(time.time())}", " ".join(text.split()))  # fmt: skip
        # Other programs can read a command line, so the text goes to the phone's input.
        self._run(ctx, "-s", serial, "shell", "-T", typed=f"exec {shlex.join(words)}\n")


def _explain(output: str) -> str:
    """Only known answers are repeated, because the others may hold private names."""
    text = output.casefold()
    if "unauthorized" in text:
        return "The phone has not allowed this computer. Please say yes on the phone."
    if "no such file" in text or "does not exist" in text:
        return "The file is not there on the phone."
    if "not found" in text or "offline" in text or "no devices" in text:
        return "The phone is not connected."
    if "permission denied" in text or "read-only" in text:
        return "Android does not allow that."
    if "no space" in text:
        return "The phone is full."
    return "The phone reported a problem."


class _PhoneAction(Action):
    permission = "phone"

    def __init__(self, link: PhoneLink) -> None:
        self.link = link

    def paired(self, ctx: Context, params: Mapping[str, str]) -> tuple[str, str]:
        """The phone that is meant: paired by the user, connected, and allowed on the phone."""
        phones = ctx.policy.phones
        wanted = params.get("phone", "").casefold().strip()
        hits = [(s, n) for s, n in phones.items() if wanted in ("", n.casefold(), s.casefold())]
        if not hits:
            raise NotAllowedError("No such phone is paired. You can do that with: sam phone pair")
        if len(hits) > 1:
            raise PCControlError(f"Which one do you mean: {', '.join(n for _, n in hits)}?")
        serial, name = hits[0]
        found = next((p for p in self.link.phones(ctx) if p.serial == serial), None)
        if found is None:
            raise PCControlError(f"{name} is not connected.")
        if found.state != "device":
            raise PCControlError(f"{name} has not allowed this computer. Please look at the phone.")
        return serial, name


class ListPhones(_PhoneAction):
    id = "phone.list"
    about = "the phones that are connected, and which of them are paired"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the connected phones", "this computer")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        data = [
            {"serial": p.serial, "model": p.model, "allowed_on_phone": p.state == "device",
             "paired": p.serial in ctx.policy.phones}
            for p in self.link.phones(ctx)
        ]  # fmt: skip
        names = ", ".join(str(p["model"] or p["serial"]) for p in data)
        return Done(f"Connected phones: {names or 'none'}.", data)


class PhoneStatus(_PhoneAction):
    id = "phone.status"
    about = "battery and Android version of a paired phone"
    params = {"phone": "optional: its name"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Look at the phone", self.paired(ctx, params)[1])

    def execute(self, ctx: Context, plan: Plan) -> Done:
        serial, name = self.paired(ctx, plan.params)
        data = self.link.status(ctx, serial)
        level = data["battery_percent"]
        battery = "unknown" if level is None else f"{level}%"
        charging = ", charging" if data["charging"] else ""
        return Done(f"{name}: battery {battery}{charging}, Android {data['android']}.", data)


def _file_name(name: str) -> str:
    """A plain name inside Downloads: no folder, and nothing that ADB takes for an option."""
    name = name.strip()
    if not _NAME_RE.match(name) or name.startswith((".", "-")) or ".." in name:
        raise BlockedError("Please give only the name of a file in the phone's Downloads.")
    if is_sensitive(Path(name)):
        raise BlockedError(f"{name} may hold passwords or keys, so I leave it alone.")
    return name


class SendFile(_PhoneAction):
    id = "phone.send"
    about = "copy one file to the Downloads of a paired phone"
    params = {"path": "full path of the file", "phone": "optional: its name"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = file(ctx, params["path"])
        if path.stat().st_size > MAX_FILE:
            raise PCControlError("The file is too big (over 500 MB).")
        serial, phone = self.paired(ctx, params)
        name = _file_name(path.name)
        if self.link.checksum(ctx, serial, name):
            raise PCControlError(f"{name} is already on the phone. I never overwrite.")
        return self.plan(
            params, "Copy a file to the phone", phone, Risk.SENSITIVE,
            changes=(f"{path} -> {INBOX}/{name}",), state=[serial, stamp(path)],
            undo="delete it on the phone",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path = Path(plan.state[1][0])
        before = digest(path, ctx)
        self.link.send(ctx, plan.state[0], path, path.name)
        return Done(f"I copied {path.name} to {plan.target}.", {"sha256": before})

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        there = self.link.checksum(ctx, plan.state[0], Path(plan.state[1][0]).name)
        return Check(there == done.data["sha256"], "both files have the same checksum")


class FetchFile(_PhoneAction):
    id = "phone.fetch"
    about = "copy one file from the Downloads of a paired phone"
    params = {
        "name": "name of the file in the phone's Downloads", "folder": "folder on this computer",
        "phone": "optional: its name",
    }  # fmt: skip

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        name = _file_name(params["name"])
        target = resolve(ctx, params["folder"], "write") / name
        if not target.parent.is_dir():
            raise PCControlError(f"There is no folder {target.parent}")
        ctx.policy.path(str(target), "write")
        if target.exists():
            raise PCControlError(f"{target} already exists. I never overwrite.")
        serial, phone = self.paired(ctx, params)
        there = self.link.checksum(ctx, serial, name)
        if not there:
            raise PCControlError("The file is not there on the phone.")
        return self.plan(
            params, "Copy a file from the phone", phone, Risk.SENSITIVE,
            changes=(f"{INBOX}/{name} -> {target}",), state=[serial, str(target), there],
            undo="files.undo puts it into the Recycle Bin",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        serial, target = plan.state[0], Path(plan.state[1])
        journal = Journal(ctx)
        journal.note("copied", target)
        self.link.fetch(ctx, serial, target.name, target)
        return Done(f"I copied {target.name} from {plan.target}. {undo_hint(journal)}", journal.id)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        same = digest(Path(plan.state[1]), ctx) == plan.state[2]
        return Check(same, "both files have the same checksum")


class Notify(_PhoneAction):
    id = "phone.notify"
    about = "show a short notification on a paired phone"
    params = {"text": "what it says", "phone": "optional: its name"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        text = " ".join(params["text"].split())
        if len(text) > 300 or not text.isprintable():
            raise PCControlError("A notification has at most 300 normal letters.")
        serial, phone = self.paired(ctx, params)
        return self.plan(
            params, "Show a notification on the phone", phone, Risk.LOW,
            changes=(f"it says: {text}",), state=[serial, text], undo="swipe it away",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        self.link.notify(ctx, plan.state[0], "SAM", plan.state[1])
        return Done(f"I sent it to {plan.target}.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(None, "Android took it; whether it is shown, only the phone knows")


def check_new_phone(link: PhoneLink, ctx: Context, serial: str) -> Phone:
    """Used by `sam phone pair`. The phone must be connected and must have said yes itself."""
    found = [p for p in link.phones(ctx) if serial in ("", p.serial)]
    if not found:
        raise PCControlError(
            "I see no such phone. Turn on 'USB debugging' on it, connect it with a cable, and "
            "say yes on the phone."
        )
    if len(found) > 1:
        raise PCControlError(f"Please name one: {', '.join(p.serial for p in found)}")
    if found[0].state != "device":
        raise PCControlError("The phone has not allowed this computer. Please say yes on it.")
    return found[0]


def without_phone(policy: Policy, name: str) -> dict[str, str]:
    """The paired phones without this one."""
    wanted = name.casefold().strip()
    kept = {s: n for s, n in policy.phones.items() if wanted not in (s.casefold(), n.casefold())}
    if len(kept) == len(policy.phones):
        raise PCControlError(f"No phone called '{name[:60]}' is paired.")
    return kept


ACTIONS = (ListPhones, PhoneStatus, SendFile, FetchFile, Notify)
