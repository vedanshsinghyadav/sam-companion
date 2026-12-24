"""`sam companion`: see and change how SAM reacts to feelings, and her modes (SAM V7)."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from sam.companion.modes import MODE_STYLES, all_modes
from sam.core.app import SamApp
from sam.core.config import COMPANION_CHOICES, COMPANION_SWITCHES
from sam.core.errors import ConfigError

EmitFn = Callable[..., None]
_RESTART = "Windows where SAM is already running use the change after a restart."
_STYLE = {"language_mix": ("mirror", "english", "hindi", "hinglish"), **MODE_STYLES}


def _choices() -> dict[str, tuple[str, ...]]:
    return {key: ("on", "off") for key in COMPANION_SWITCHES} | COMPANION_CHOICES | _STYLE


def add_companion_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam companion` to the main CLI parser."""
    parser = sub.add_parser("companion", help="Feelings, tone, and modes (V7).")
    commands = parser.add_subparsers(dest="companion_command")
    commands.add_parser("status", help="Show all settings and modes.")
    change = commands.add_parser(
        "set",
        help="Change one setting, such as: set notice_feelings off",
        epilog="; ".join(f"{key}: {'|'.join(values)}" for key, values in _choices().items()),
    )
    change.add_argument("key", choices=sorted(_choices()))
    change.add_argument("value")
    mode = commands.add_parser("mode", help="Choose the mode SAM starts with.")
    mode.add_argument("name")
    add = commands.add_parser("add-mode", help="Add or replace a mode of your own.")
    add.add_argument("name", help="Lower-case letters, digits, underscores.")
    add.add_argument("--manner", required=True, help="How SAM should talk, in your words.")
    for key, values in MODE_STYLES.items():
        add.add_argument(f"--{key.replace('_', '-')}", dest=key, choices=values)
    remove = commands.add_parser("remove-mode", help="Remove a mode of your own.")
    remove.add_argument("name")


def _set(app: SamApp, key: str, value: str) -> None:
    allowed = _choices()[key]
    if value not in allowed:
        raise ConfigError(f"{key} must be one of: {', '.join(allowed)}.")
    if key in _STYLE:
        app.save_companion_config({}, style={key: value})
    else:
        app.save_companion_config({key: value == "on" if key in COMPANION_SWITCHES else value})


def handle_companion_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run `sam companion`."""
    app.start()
    try:
        command = args.companion_command or "status"
        payload: dict[str, Any] = {"ok": True}
        own = dict(app.config.get("companion", {}).get("custom_modes", {}))
        if command == "set":
            _set(app, args.key, args.value)
        elif command == "mode":
            if args.name not in all_modes(own):
                raise ConfigError(f"There is no mode '{args.name}'. See: sam companion status")
            if args.name in own:
                app.save_companion_config({"custom_mode": args.name})
            else:
                app.save_companion_config({"custom_mode": None}, mode=args.name)
        elif command == "add-mode":
            style = {key: getattr(args, key) for key in MODE_STYLES if getattr(args, key)}
            own[args.name] = {"manner": args.manner} | style
            app.save_companion_config({"custom_modes": own})
        elif command == "remove-mode":
            if own.pop(args.name, None) is None:
                raise ConfigError(f"There is no mode of your own called '{args.name}'.")
            changes: dict[str, Any] = {"custom_modes": own}
            if app.config["companion"].get("custom_mode") == args.name:
                changes["custom_mode"] = None
            app.save_companion_config(changes)
        if command != "status":
            payload["note"] = _RESTART
        emit(
            payload | app.companion_status(),
            as_json=bool(args.as_json),
            title="SAM Companion",
        )
        return 0
    finally:
        app.shutdown()
