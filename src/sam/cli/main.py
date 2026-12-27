"""Beginner-friendly command-line interface for SAM V1 (`v0.1.0`)."""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sam import APP_NAME, ROADMAP_VERSION, __version__


def build_parser() -> argparse.ArgumentParser:
    from sam.cli.app_cli import add_app_subparser
    from sam.cli.avatar_cli import add_avatar_subparser
    from sam.cli.chat_cli import add_chat_subparser
    from sam.cli.companion_cli import add_companion_subparser
    from sam.cli.memory_cli import add_memory_subparser
    from sam.cli.pc_cli import add_pc_subparser
    from sam.cli.vision_cli import add_vision_subparsers
    from sam.cli.voice_cli import add_voice_subparser

    parser = argparse.ArgumentParser(
        prog="sam",
        description=f"{APP_NAME} — Personal AI Companion ({ROADMAP_VERSION} / v{__version__})",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} {ROADMAP_VERSION} (v{__version__})",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="SAM workspace root directory (defaults to current directory).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print structured JSON output instead of human-readable text.",
    )

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="Display SAM version information.")
    sub.add_parser("start", help="Start SAM, verify foundation health, and report status.")
    sub.add_parser("health", help="Show application health and active modes.")

    cfg = sub.add_parser("config", help="Inspect, validate, or reset SAM configuration.")
    cfg.add_argument("--check", action="store_true", help="Validate configuration strictly.")
    cfg.add_argument(
        "--reset",
        action="store_true",
        help="Back up local_config.json and reset it to safe defaults.",
    )

    mods = sub.add_parser("modules", help="List or toggle registered local modules.")
    group = mods.add_mutually_exclusive_group()
    group.add_argument("--enable", metavar="MODULE_ID", help="Enable a registered module.")
    group.add_argument("--disable", metavar="MODULE_ID", help="Disable a registered module.")
    group.add_argument(
        "--graph",
        action="store_true",
        help="Inspect module dependency graph, start/shutdown order, and recovery hints.",
    )

    res = sub.add_parser("resources", help="Show read-only CPU, RAM, disk, and battery status.")
    res.add_argument(
        "--gpu",
        action="store_true",
        help="Perform a single lazy on-demand NVIDIA VRAM check.",
    )

    sub.add_parser("personality", help="Inspect read-only Personality Constitution status.")

    diag = sub.add_parser("diagnose", help="Run full read-only V1 self-diagnostics.")
    diag.add_argument(
        "--gpu",
        action="store_true",
        help="Include a single lazy on-demand NVIDIA VRAM check.",
    )

    sub.add_parser("shutdown", help="Record clean shutdown state (V1 runs no background daemon).")
    add_memory_subparser(sub)
    add_voice_subparser(sub)
    add_chat_subparser(sub)
    add_companion_subparser(sub)
    add_avatar_subparser(sub)
    add_pc_subparser(sub)
    add_vision_subparsers(sub)
    add_app_subparser(sub)
    return parser


def _use_utf8_output() -> None:
    """Emit UTF-8 when piped, so Hindi output never depends on the Windows ANSI codepage."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and stream.encoding.lower() != "utf-8":
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def _emit(payload: dict[str, Any], *, as_json: bool, title: str) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    print(f"=== {title} ===")
    for key, value in payload.items():
        if isinstance(value, (dict, list)):
            print(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            print(f"{key}: {value}")


def _show_version(*, as_json: bool) -> int:
    payload = {
        "ok": True,
        "app": APP_NAME,
        "roadmap_version": ROADMAP_VERSION,
        "version": __version__,
        "tag": f"v{__version__}",
    }
    _emit(payload, as_json=as_json, title="SAM Version")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning POSIX-style exit codes (0=ok, 1=error, 2=usage)."""
    _use_utf8_output()
    words = list(sys.argv[1:] if argv is None else argv)
    if words in (["version"], ["--json", "version"]):  # Needs nothing else of SAM.
        return _show_version(as_json=len(words) == 2)

    from sam.cli.app_cli import handle_app_command
    from sam.cli.avatar_cli import handle_avatar_command
    from sam.cli.chat_cli import handle_chat_command
    from sam.cli.companion_cli import handle_companion_command
    from sam.cli.memory_cli import handle_memory_command
    from sam.cli.pc_cli import handle_pc_command
    from sam.cli.vision_cli import handle_vision_command
    from sam.cli.voice_cli import handle_voice_command
    from sam.core.app import SamApp
    from sam.core.config import validate_config
    from sam.core.errors import ResourceMonitorError, SamError

    parser = build_parser()
    args = parser.parse_args(argv)
    app = SamApp(root=args.root)

    try:
        cmd = args.command

        if cmd == "version":
            return _show_version(as_json=args.as_json)

        if cmd == "start":
            status = app.start()
            _emit(status, as_json=args.as_json, title=f"SAM {ROADMAP_VERSION} (v{__version__})")
            return 0 if status["ok"] else 1

        if cmd == "health":
            status = app.start()
            try:
                _emit(status, as_json=args.as_json, title="SAM Health")
                return 0 if status["ok"] else 1
            finally:
                app.shutdown()

        if cmd == "config":
            if args.reset:
                defaults, backup = app.config_manager.reset_to_defaults()
                payload: dict[str, Any] = {
                    "ok": True,
                    "action": "reset_to_defaults",
                    "backup": str(backup) if backup else None,
                    "config": defaults,
                }
                _emit(payload, as_json=args.as_json, title="SAM Configuration Reset")
                return 0

            result = app.config_manager.load(recover=not args.check)
            errors = validate_config(result.config)
            payload = {
                "ok": not errors and not result.recovered,
                "source": result.source,
                "recovered": result.recovered,
                "warnings": result.warnings or [],
                "validation_errors": errors,
                "config": result.config,
            }
            _emit(payload, as_json=args.as_json, title="SAM Configuration")
            return 0 if not errors else 1

        if cmd == "modules":
            app.start()
            try:
                if args.enable:
                    outcome = app.set_module_enabled(args.enable, True)
                    _emit(outcome, as_json=args.as_json, title="Enable Module")
                    return 0 if outcome["ok"] else 1
                if args.disable:
                    outcome = app.set_module_enabled(args.disable, False)
                    _emit(outcome, as_json=args.as_json, title="Disable Module")
                    return 0 if outcome["ok"] else 1
                if args.graph:
                    graph = app.registry.diagnose_graph()
                    _emit(graph, as_json=args.as_json, title="Module Dependency Graph")
                    return 0 if graph["ok"] else 1
                payload = {"ok": True, "modules": app.registry.list_modules()}
                _emit(payload, as_json=args.as_json, title="Registered Modules")
                return 0
            finally:
                app.shutdown()

        if cmd == "resources":
            app.start()
            try:
                if app.resource_monitor is None:
                    raise ResourceMonitorError("Resource monitor unavailable.")
                snap = app.resource_monitor.snapshot(
                    include_gpu=bool(args.gpu),
                    disk_path=str(app.paths.root),
                )
                payload = {"ok": True, "resources": snap.to_dict()}
                _emit(payload, as_json=args.as_json, title="System Resources")
                return 0
            finally:
                app.shutdown()

        if cmd == "personality":
            app.start()
            try:
                if app.constitution is None:
                    payload = {
                        "ok": False,
                        "safe_mode": True,
                        "errors": app.startup_errors,
                    }
                    _emit(payload, as_json=args.as_json, title="Personality Status (SAFE MODE)")
                    return 1
                active = str(app.config.get("modes", {}).get("personality_mode", "companion"))
                payload = {"ok": True, "personality": app.constitution.summary(active_mode=active)}
                _emit(payload, as_json=args.as_json, title="Personality Constitution (Read-Only)")
                return 0
            finally:
                app.shutdown()

        if cmd == "diagnose":
            report = app.diagnose(include_gpu=bool(args.gpu))
            ok = bool(report["health"]["ok"])
            _emit(report, as_json=args.as_json, title="SAM Self-Diagnostics")
            return 0 if ok else 1

        if cmd == "shutdown":
            app.start()
            result_stop = app.shutdown()
            _emit(result_stop, as_json=args.as_json, title="SAM Shutdown")
            return 0 if result_stop["ok"] else 1

        if cmd == "memory":
            return handle_memory_command(app, args, emit=_emit)

        if cmd == "voice":
            return handle_voice_command(app, args, emit=_emit)

        if cmd == "chat":
            return handle_chat_command(app, args, emit=_emit)

        if cmd == "companion":
            return handle_companion_command(app, args, emit=_emit)
        if cmd == "avatar":
            return handle_avatar_command(app, args, emit=_emit)
        if cmd == "pc":
            return handle_pc_command(app, args, emit=_emit)
        if cmd in ("vision", "phone", "home"):
            return handle_vision_command(app, args, emit=_emit)

        if cmd == "app":
            return handle_app_command(app, args, emit=_emit)

        parser.error(f"Unknown command: {cmd}")
        return 2
    except SamError as exc:
        _emit({"ok": False, "error": str(exc)}, as_json=args.as_json, title="SAM Error")
        return 1
    except Exception as exc:
        _emit(
            {"ok": False, "error": f"Unexpected error: {exc}"},
            as_json=args.as_json,
            title="SAM Unexpected Error",
        )
        return 1
    finally:
        if app.running:
            app.shutdown()
