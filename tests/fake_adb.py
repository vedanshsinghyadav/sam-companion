"""Stands in for `adb` in tests: a phone whose files are a folder next to this program."""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
import sys
from pathlib import Path

here = Path(sys.argv[1])
arguments = sys.argv[2:]
state = json.loads((here / "phone.json").read_text(encoding="utf-8"))
with (here / "calls.txt").open("a", encoding="utf-8") as calls:
    calls.write(json.dumps(arguments) + "\n")


def fail(text: str) -> None:
    print(text)
    sys.exit(1)


if arguments[0] == "kill-server":
    sys.exit()
if arguments[0] == "devices":
    print("List of devices attached")
    for serial, how in state["phones"].items():
        print(f"{serial}  {how} product:x model:Test_Phone device:y transport_id:1")
    sys.exit()
serial, command, rest = arguments[1], arguments[2], arguments[3:]
if state["phones"].get(serial) != "device":
    fail(f"adb: device '{serial}' not found")
if command == "push":
    if state.get("full"):
        fail("adb: error: failed to copy: No space left on device")
    target = here / "sdcard" / Path(rest[1]).name
    shutil.copyfile(rest[0], target)
    if state.get("damages"):
        target.write_bytes(b"damaged")
elif command == "pull":
    shutil.copyfile(here / "sdcard" / Path(rest[0]).name, rest[1])
else:
    line = rest[0]
    if line == "-T":  # Then the command comes from the input, where no other program can read it.
        line = sys.stdin.buffer.read().decode("utf-8").removeprefix("exec ")
        with (here / "typed.txt").open("a", encoding="utf-8") as typed:
            typed.write(line)
    words = shlex.split(line)  # Like the shell of the phone.
    if words[0] == "sha256sum":
        path = here / "sdcard" / Path(words[1]).name
        if not path.is_file():
            fail(f"sha256sum: {words[1]}: No such file or directory")
        print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {words[1]}")
    elif words[0] == "dumpsys":
        print(
            "Current Battery Service state:\n  AC powered: false\n  USB powered: true\n  level: 81"
        )
    elif words[0] == "getprop":
        print("16")
    elif words[:3] != ["cmd", "notification", "post"]:
        fail("unknown command")
