"""`sam vision`, `sam phone`, and `sam home`: seeing on request, and connected devices (SAM V10).

Each command does one thing that the user typed. Everything runs through PC control, with the
same permissions, the same typed yes, and the same log.
"""

from __future__ import annotations

import argparse
import getpass
import sys
import time
from collections.abc import Callable
from typing import Any

from sam.cli.pc_cli import _do, _notice, _pc
from sam.core.app import SamApp
from sam.pc_control.errors import NotAllowedError, PCControlError

EmitFn = Callable[..., None]
_SOURCES = (
    "window (the front one), window:NAME, screen, copied, or the full path of a picture, PDF, "
    "Word, Excel, PowerPoint, or text file"
)
_CAMERA_WAIT_S = 45.0


def add_vision_subparsers(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach the V10 commands to the main CLI parser."""
    vision = sub.add_parser("vision", help="Let SAM look at something, once, when you ask (V10).")
    commands = vision.add_subparsers(dest="vision_command")
    commands.add_parser("status", help="Show what SAM may see and what she can read.")
    commands.add_parser("on", help="Allow SAM to take a picture of the screen when you ask.")
    commands.add_parser("off", help="Take back every permission to see: screen, input, camera.")
    commands.add_parser("windows", help="List the open windows.")
    read = commands.add_parser("read", help="Look at something once and show the text in it.")
    ask = commands.add_parser("ask", help="Look at something once and answer a question about it.")
    ask.add_argument("question")
    for parser in (read, ask):
        parser.add_argument("source", nargs="?", default="window", help=_SOURCES)
        parser.add_argument("--pages", default="", help="Pages of a PDF, such as 3 or 1-5.")
    read.add_argument("--copy", action="store_true", help="Put the text on the clipboard.")
    read.add_argument("--export", metavar="FILE", help="Save the text as a new document.")
    parts = commands.add_parser("parts", help="Show the buttons and fields of a window.")
    parts.add_argument("window", nargs="?", default="")
    camera = commands.add_parser("camera", help="Take one picture with the camera and read it.")
    camera.add_argument("--camera", default="", help="Part of the camera's name.")
    camera.add_argument("--ask", default="", metavar="QUESTION")
    camera.add_argument("--list", action="store_true", help="Only list the cameras.")

    phone = sub.add_parser("phone", help="An Android phone that you paired (V10).")
    calls = phone.add_subparsers(dest="phone_command")
    calls.add_parser("status", help="Show the paired phones and their battery.")
    pair = calls.add_parser("pair", help="Allow a connected phone.")
    pair.add_argument("serial", nargs="?", default="")
    pair.add_argument("--name", default="")
    remove = calls.add_parser("remove", help="Take back the pairing of a phone.")
    remove.add_argument("name")

    home = sub.add_parser("home", help="A Home Assistant server in your network (V10).")
    orders = home.add_subparsers(dest="home_command")
    orders.add_parser("status", help="Show the connection and the allowed devices.")
    connect = orders.add_parser("connect", help="Connect a server. Asks for its access key.")
    connect.add_argument("address", help="Such as http://homeassistant.local:8123")
    orders.add_parser("disconnect", help="Forget the server, its access key, and all devices.")
    orders.add_parser("devices", help="List the devices that the server knows.")
    for name, about in (("allow", "Let SAM use"), ("forbid", "Take back")):
        device = orders.add_parser(name, help=f"{about} one device.")
        device.add_argument("device", help="Such as light.kitchen")


def _permit(app: SamApp, changes: dict[str, bool], **more: Any) -> None:
    permissions = dict(app.config.get("pc", {}).get("permissions", {})) | changes
    app.save_pc_config({"permissions": permissions} | more)


def _look(app: SamApp, source: str, pages: str) -> dict[str, Any]:
    if source in ("window", "screen", "copied") or source.startswith("window:"):
        if source == "copied":
            return _do(app, "screen.copied", {}, plan_only=False)
        name = "screen" if source == "screen" else source.partition(":")[2]
        return _do(app, "screen.read", {"window": name} if name else {}, plan_only=False)
    values = {"path": source} | ({"pages": pages} if pages else {})
    return _do(app, "documents.read", values, plan_only=False)


def _answer(app: SamApp, question: str) -> None:
    """Let the model answer from what SAM has just seen."""
    from sam.cli.chat_cli import _show
    from sam.core.language import Language, detect_language

    engine = app.conversation
    if engine is None:
        raise PCControlError("Conversation is turned off, so there is no AI model to ask.")
    language = detect_language(question) or Language("english")
    with engine.explain_last_look(question, language) as reply:
        _show(reply)
    _notice("Written by an AI model from what I saw. Please check it.")


def _wait_for_enter(stop: Callable[[], bool]) -> bool:
    """The picture is taken when the user presses Enter, and never by itself."""
    import msvcrt

    _notice("The camera is on. Press Enter to take the picture, or Esc to turn it off.")
    end = time.monotonic() + _CAMERA_WAIT_S
    while not stop() and time.monotonic() < end:
        if msvcrt.kbhit():
            key = msvcrt.getwch()
            if key in ("\r", "\n"):
                return True
            if key in ("\x1b", "\x03", "q"):
                return False
        time.sleep(0.05)
    return False


def _vision(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    command = args.vision_command or "status"
    if command == "status":
        return {"ok": True} | app.vision_status()
    if command == "on":
        _permit(app, {"screen": True}, enabled=True)
        _notice("I look only when you ask, once each time. Take it back with: sam vision off")
        return {"ok": True} | app.vision_status()
    if command == "off":
        _permit(app, {"screen": False, "input": False, "camera": False})
        return {"ok": True} | app.vision_status()
    if command == "windows":
        return _do(app, "screen.windows", {}, plan_only=False)
    if command == "parts":
        values = {"window": args.window} if args.window else {}
        return _do(app, "screen.parts", values, plan_only=False)
    if command == "camera":
        if args.list:
            return _do(app, "camera.list", {}, plan_only=False)
        if sys.stdin.isatty():
            _pc(app).eyes.camera_wait = _wait_for_enter
        values = {"camera": args.camera} if args.camera else {}
        result = _do(app, "camera.photo", values, plan_only=False)
        if result["ok"] and args.ask:
            _answer(app, args.ask)
        return result
    result = _look(app, args.source, args.pages)
    if not result["ok"]:
        return result
    if command == "ask":
        _answer(app, args.question)
        return {"ok": True, "message": ""}
    text = str(result["data"]["text"])
    if args.copy:
        from sam.vision.capture import copy_text

        copy_text(text)
        _notice("The text is on the clipboard.")
    if args.export:
        if not text.strip():
            raise PCControlError("There is no text to save.")
        saved = _do(app, "documents.create", {"path": args.export, "text": text}, plan_only=False)
        _notice(str(saved["message"]))
        if not saved["ok"]:
            return saved
    return result


def _context(app: SamApp) -> Any:
    from sam.pc_control.model import Context

    return Context(app.pc_policy(), app.paths.data_dir / "pc")


def _need(app: SamApp, area: str) -> None:
    app.pc_policy().require(area)


def _phone(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    from sam.devices.phone import check_new_phone, without_phone

    command, pc = args.phone_command or "status", _pc(app)
    phones = dict(app.pc_policy().phones)
    if command == "remove":  # Always possible, also while everything is turned off.
        app.save_pc_config({"phones": without_phone(app.pc_policy(), args.name)})
        _notice("I no longer use this phone. To make it forget this computer as well, choose "
                "'Revoke USB debugging authorizations' in its developer options.")  # fmt: skip
        return {"ok": True, "paired": dict(app.pc_policy().phones)}
    if command == "status":
        status: dict[str, Any] = {"ok": True, "paired": phones, "adb": pc.phone.problem() or "ok"}
        if phones and not pc.phone.problem():
            for name in phones.values():
                try:
                    status[name] = _do(app, "phone.status", {"phone": name}, plan_only=False)[
                        "message"
                    ]
                except PCControlError as exc:
                    status[name] = str(exc)
        return status
    _need(app, "phone")
    found = check_new_phone(pc.phone, _context(app), args.serial)
    name = " ".join((args.name or found.model or "my phone").split())[:60]
    if name.casefold() in (n.casefold() for s, n in phones.items() if s != found.serial):
        raise PCControlError(f"Another phone is called {name}. Please add --name NAME")
    app.save_pc_config({"phones": phones | {found.serial: name}})
    return {"ok": True, "paired": dict(app.pc_policy().phones)}


def _home(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    from sam.devices.home import HomeAssistantLink, check_address, check_new_device

    command, pc = args.home_command or "status", _pc(app)
    policy = app.pc_policy()
    devices = dict(policy.home_devices)
    if command == "status":
        return {
            "ok": True, "address": policy.home_address or "not connected",
            "access_key": "saved, encrypted by Windows" if pc.home_key.path.is_file() else "none",
            "devices": devices, "allowed": "home" in policy.permissions and policy.enabled,
        }  # fmt: skip
    if command == "disconnect":
        pc.home_key.remove()
        app.save_pc_config({"home": {"address": "", "devices": {}}})
        _notice("I forgot the server and its access key. Please also delete the key in Home "
                "Assistant: your profile, Security, Long-lived access tokens.")  # fmt: skip
        return {"ok": True}
    if command == "forbid":
        kept = {d: n for d, n in devices.items()
                if args.device.casefold() not in (d, n.casefold())}  # fmt: skip
        if len(kept) == len(devices):
            raise PCControlError(f"{args.device} is not on the list.")
        app.save_pc_config({"home": {"address": policy.home_address, "devices": kept}})
        return {"ok": True, "devices": kept}
    _need(app, "home")
    if command == "connect":
        address = check_address(args.address)
        if not sys.stdin.isatty():
            raise PCControlError("The access key must be typed at a terminal.")
        if address.startswith("http://"):
            _notice("Note: with http://, others in your home network could read the access key.")
        key = getpass.getpass("Access key from Home Assistant (nothing is shown): ")
        HomeAssistantLink(address, key.strip).states()  # Fails here if one of them is wrong.
        pc.home_key.save(key, address)
        same = address == policy.home_address
        app.save_pc_config({"home": {"address": address, "devices": devices if same else {}}})
        _notice("Connected. See the devices with: sam home devices")
        return {"ok": True, "address": address}
    if not policy.home_address:
        raise NotAllowedError("No smart home is connected. Start with: sam home connect ADDRESS")
    if command == "devices":
        return _do(app, "home.list", {}, plan_only=False)
    device = args.device.strip().casefold()
    name = check_new_device(pc.home_link(_context(app)), device)
    app.save_pc_config(
        {"home": {"address": policy.home_address, "devices": devices | {device: name}}}
    )
    return {"ok": True, "devices": dict(app.pc_policy().home_devices)}


def handle_vision_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run `sam vision`, `sam phone`, or `sam home`."""
    from sam.cli.pc_cli import _print_result

    app.start()
    work = {"vision": _vision, "phone": _phone, "home": _home}[args.command]
    try:
        payload = work(app, args)
        if "message" in payload and not args.as_json:
            data = payload.get("data")
            if isinstance(data, dict) and "text" in data:
                _notice(f"{payload['message']} Certainty: {data['certainty']}.")
                print(data["text"])
            elif payload["message"]:
                _print_result(payload)
        else:
            emit(payload, as_json=args.as_json, title=f"SAM {args.command.capitalize()}")
        return 0 if payload["ok"] else 1
    finally:
        app.shutdown()
