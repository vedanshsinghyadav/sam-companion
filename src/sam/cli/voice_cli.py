"""`sam voice` commands (SAM V4).

Privacy rules:
- Only `listen` opens the microphone, and it shows RECORDING the whole time.
- Audio stays in RAM. Recognized text is shown for review and is never saved or logged.
- Text to speak comes from a prompt or stdin, never from the command line, because
  command lines end up in shell history.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from typing import Any

from sam.cli.memory_cli import _read_stdin_utf8
from sam.core.app import SamApp
from sam.voice import VoiceManager
from sam.voice.audio import list_devices
from sam.voice.errors import VoiceError, VoiceInputError

EmitFn = Callable[..., None]
_POLL_S = 0.05


def add_voice_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam voice <command>` to the main CLI parser."""
    voice = sub.add_parser("voice", help="Push-to-talk speech input and speech output (V4).")
    vsub = voice.add_subparsers(dest="voice_command", required=True)
    vsub.add_parser("status", help="Show whether voice packages and models are ready.")
    vsub.add_parser("devices", help="List microphones and speakers without opening them.")
    ls = vsub.add_parser("listen", help="Record once, then show the recognized text for review.")
    ls.add_argument("--language", choices=("auto", "hi", "en"), default=None)
    ls.add_argument(
        "--seconds",
        type=float,
        default=None,
        help="Stop by itself after this many seconds (required without a terminal).",
    )
    sp = vsub.add_parser("say", help="Speak text offline; press Enter to stop.")
    sp.add_argument("--text-stdin", action="store_true", help="Read the text from stdin.")


def _notice(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _enter_pressed() -> bool:
    """Check for Enter without blocking, so time limits and errors still work."""
    if sys.platform != "win32" or not _interactive():
        return False
    import msvcrt

    pressed = False
    while msvcrt.kbhit():
        key = msvcrt.getwch()
        if key == "\x03":
            raise KeyboardInterrupt
        pressed = pressed or key in "\r\n"
    return pressed


def _require_voice(app: SamApp) -> VoiceManager:
    if app.voice_manager is None:
        raise VoiceError("Voice is turned off. Turn it on with: sam modules --enable voice")
    return app.voice_manager


def _record(mgr: VoiceManager, *, seconds: float | None) -> Any:
    """Record until Enter, the time limit, or the maximum length. Always frees the mic."""
    mgr.start_recording()
    try:
        how = f"stops after {seconds:g} s" if seconds else "press Enter to stop"
        _notice(f"● RECORDING — {how}")
        started = time.monotonic()
        while mgr.recording_active():
            if _enter_pressed() or (seconds and time.monotonic() - started >= seconds):
                break
            time.sleep(_POLL_S)
        clip = mgr.stop_recording()
    finally:
        mgr.cancel_recording()
        _notice("■ Microphone off")
    return clip


def _review(text: str) -> tuple[str, str]:
    """Let the user accept, edit, or discard the recognized text."""
    _notice(f"\nI heard: {text}")
    while True:
        choice = input("[A]ccept, [E]dit, or [D]iscard? ").strip().lower()
        if choice in ("a", "accept"):
            return "accepted", text
        if choice in ("d", "discard"):
            return "discarded", ""
        if choice in ("e", "edit"):
            edited = input("Correct text: ").strip()
            if edited:
                return "edited", edited


def _listen(app: SamApp, mgr: VoiceManager, args: argparse.Namespace) -> dict[str, Any]:
    cfg = app.config.get("voice", {})
    interactive = _interactive()
    if args.seconds is not None and not 0.5 <= args.seconds <= 300:
        raise VoiceInputError("--seconds must be between 0.5 and 300.")
    if not interactive and args.seconds is None:
        raise VoiceInputError("Without a terminal, --seconds is required to limit the recording.")
    language = args.language or str(cfg.get("stt", {}).get("language", "auto"))

    _notice("Loading the speech model...")
    mgr.prepare_listening()
    if interactive and cfg.get("press_enter_to_record", True):
        input("Press Enter to start recording (Ctrl+C to cancel). ")
    clip = _record(mgr, seconds=args.seconds)
    _notice("Recognizing...")
    result = mgr.transcribe(clip, language=None if language == "auto" else language)
    del clip

    payload: dict[str, Any] = {
        "ok": True,
        "language": result.language,
        "language_probability": result.language_probability,
        "audio_seconds": result.audio_seconds,
        "elapsed_seconds": result.elapsed_seconds,
        "model": result.model,
    }
    if result.is_empty:
        return payload | {"ok": False, "review": "nothing_heard", "text": ""}
    review, text = _review(result.text) if interactive else ("not_reviewed", result.text)
    payload |= {"review": review, "text": text}
    if review in ("accepted", "edited"):
        payload["reply"] = app.submit_text(text, source="voice")
        if payload["reply"] is None:
            _notice("SAM cannot answer yet: her AI brain comes in a later version.")
    return payload


def _say(mgr: VoiceManager, args: argparse.Namespace) -> dict[str, Any]:
    if args.text_stdin:
        text = _read_stdin_utf8()
    elif _interactive():
        text = input("Text to speak: ")
    else:
        raise VoiceInputError("Without a terminal, use --text-stdin.")
    # A lone or mostly `?` text means PowerShell replaced Hindi letters before SAM saw them.
    if text.strip() and not any(c.isalnum() for c in text) and "?" in text:
        raise VoiceInputError("The text arrived as '?' marks. See the README about PowerShell.")
    if _interactive():
        _notice("Speaking — press Enter to stop")
    finished = mgr.speak(text, should_stop=_enter_pressed)
    return {"ok": True, "finished": finished, "voice": mgr.tts.model_name}


def handle_voice_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run one `sam voice` command."""
    app.start()
    try:
        for warning in app.startup_warnings:
            _notice(f"Warning: {warning}")
        command = str(args.voice_command)
        if command == "devices":
            _require_voice(app)
            found = list_devices()
            payload: dict[str, Any] = {"ok": True}
            for key, is_input in (("microphones", True), ("speakers", False)):
                payload[key] = [
                    {"name": d.name, "default": d.is_default}
                    for d in found
                    if d.is_input is is_input
                ]
            title = "Audio Devices"
        elif command == "status":
            payload, title = _require_voice(app).status(), "SAM Voice Status"
        elif command == "listen":
            payload, title = _listen(app, _require_voice(app), args), "Heard"
        else:
            payload, title = _say(_require_voice(app), args), "Speech"
        emit(payload, as_json=bool(args.as_json), title=title)
        return 0 if payload["ok"] else 1
    except KeyboardInterrupt:
        _notice("Cancelled. The microphone is off and nothing was kept.")
        return 1
    finally:
        app.shutdown()
