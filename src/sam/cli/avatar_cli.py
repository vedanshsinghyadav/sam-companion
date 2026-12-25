"""`sam avatar`: SAM's 2D figure on the desktop (SAM V8)."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Iterator
from typing import Any

from sam.avatar.character import find_character, load_character
from sam.avatar.errors import AvatarError
from sam.avatar.expressions import AvatarState, Expression
from sam.core.app import SamApp
from sam.core.config import AVATAR_CHOICES, AVATAR_SWITCHES
from sam.core.errors import ConfigError

EmitFn = Callable[..., None]
_RESTART = "Windows where SAM is already running use the change after a restart."
_SETTINGS = (*AVATAR_SWITCHES[1:], *AVATAR_CHOICES, "character", "size", "position")
_DEMO_S = 2.5


def add_avatar_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam avatar` to the main CLI parser."""
    parser = sub.add_parser("avatar", help="SAM's 2D figure on the desktop (V8).")
    commands = parser.add_subparsers(dest="avatar_command")
    commands.add_parser("status", help="Show the settings and all characters.")
    commands.add_parser("on", help="Show the avatar in conversations from now on.")
    commands.add_parser("off", help="Do not show the avatar.")
    show = commands.add_parser("show", help="Show the avatar now, without a conversation.")
    show.add_argument("--demo", action="store_true", help="Go through all faces and states.")
    show.add_argument("--seconds", type=float, default=None, help="Close after this time.")
    change = commands.add_parser(
        "set",
        help="Change one setting, such as: set size 420",
        epilog="Switches take on or off. position takes 'auto' or two numbers such as 100,200. "
        + "; ".join(f"{key}: {'|'.join(values)}" for key, values in AVATAR_CHOICES.items()),
    )
    change.add_argument("key", choices=_SETTINGS)
    change.add_argument("value")
    check = commands.add_parser("check", help="Check a character without showing it.")
    check.add_argument("name")


def _notice(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _parsed(key: str, value: str) -> Any:
    """Turn the typed value into what the settings file holds."""
    if key in AVATAR_SWITCHES:
        if value not in ("on", "off"):
            raise ConfigError(f"{key} must be on or off.")
        return value == "on"
    try:
        if key == "size":
            return int(value)
        if key == "position":
            return None if value == "auto" else [int(part) for part in value.split(",")]
    except ValueError:
        raise ConfigError(f"{key} needs whole numbers.") from None
    return value


def _demo() -> Iterator[tuple[AvatarState, Expression]]:
    while True:
        for expression in Expression:
            yield AvatarState.IDLE, expression
        for state in AvatarState:
            if state not in (AvatarState.IDLE, AvatarState.INTERRUPTED):
                yield state, Expression.NEUTRAL


def _show(app: SamApp, *, demo: bool, seconds: float | None) -> dict[str, Any]:
    if seconds is not None and not 0.1 <= seconds <= 86_400:
        raise AvatarError("--seconds must be between 0.1 and 86400.")
    if problem := app.open_avatar(if_wanted=False):
        raise AvatarError(problem)
    avatar = app.avatar
    if avatar is None:
        raise AvatarError("The avatar is not available.")
    _notice(
        "Drag the figure to move it, turn the mouse wheel over it to resize it, and click it "
        "with the right button for a menu. Ctrl+C ends it here."
    )
    started = time.monotonic()
    steps, next_step = _demo(), started
    try:
        while avatar.is_open and (seconds is None or time.monotonic() - started < seconds):
            if demo and time.monotonic() >= next_step:
                state, expression = next(steps)
                next_step += _DEMO_S
                avatar.show_state(state)
                avatar.feel(expression)
                _notice(state.value if expression is Expression.NEUTRAL else expression.value)
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    if avatar.problem:
        raise AvatarError(avatar.problem)
    return {"ok": True, "seconds": round(time.monotonic() - started, 1)}


def _check(app: SamApp, name: str) -> dict[str, Any]:
    character = load_character(find_character(name, app.paths.data_dir / "avatars"))
    return {
        "ok": True,
        "name": character.name,
        "title": character.title,
        "author": character.author,
        "licence": character.licence,
        "shapes": len(character.shapes),
    }


def handle_avatar_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run `sam avatar`."""
    app.start()
    try:
        command = args.avatar_command or "status"
        if command == "show":
            payload = _show(app, demo=args.demo, seconds=args.seconds)
        elif command == "check":
            payload = _check(app, args.name)
        else:
            payload = {"ok": True}
            if command in ("on", "off"):
                app.save_avatar_config({"enabled": command == "on"})
            elif command == "set":
                value = _parsed(args.key, args.value)
                if args.key == "character":  # A character that cannot be drawn is not saved.
                    _check(app, value)
                app.save_avatar_config({args.key: value})
            if command != "status":
                payload["note"] = _RESTART
            payload |= app.avatar_status()
        emit(payload, as_json=bool(args.as_json), title="SAM Avatar")
        return 0
    finally:
        app.shutdown()
