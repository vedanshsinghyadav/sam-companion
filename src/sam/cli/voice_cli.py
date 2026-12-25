"""`sam voice` commands (SAM V4 and V5).

Privacy rules:
- Only `listen` and `standby` open the microphone, and both show it the whole time.
- `standby` runs only in the foreground, and only after `sam voice wake on`.
- The conversation is kept in RAM until standby ends; it is never saved or logged.
- Audio stays in RAM. Recognized text is shown for review and is never saved or logged.
- Text to speak comes from a prompt or stdin, never from the command line, because
  command lines end up in shell history.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from sam.cli.hints import ready_to_paste
from sam.cli.memory_cli import _read_stdin_utf8
from sam.core.app import SamApp
from sam.voice import VoiceManager
from sam.voice.activation import ActivationState
from sam.voice.audio import list_devices
from sam.voice.errors import VoiceError, VoiceInputError
from sam.voice.interfaces import SpokenAnswer, Transcript
from sam.voice.phrases import add_phrase, look_up_sounds, remove_phrase, set_phrase_enabled

EmitFn = Callable[..., None]
_POLL_S = 0.05
_KEY_POLL_S = 0.1
# Spoken while the conversation engine is off, so the user knows the command was heard.
_NO_ANSWER = {
    "hi": "मैंने सुन लिया, लेकिन मैं अभी जवाब नहीं दे सकती।",
    "en": "I heard you, but I can't answer yet.",
}
_STATE_TEXT = {
    ActivationState.STANDBY: "○ STANDBY — microphone ON, waiting for a wake phrase",
    ActivationState.LISTENING: "● LISTENING — microphone ON, speak now",
    ActivationState.PROCESSING: "… Thinking — microphone off",
    ActivationState.SPEAKING: "♪ Speaking — microphone off",
    ActivationState.INTERRUPTIBLE: "♪ Answering — microphone ON, you may interrupt",
    ActivationState.MUTED: "■ MUTED — microphone off; press M to listen again",
    ActivationState.ERROR: "■ Problem — microphone off",
    ActivationState.DISABLED: "■ Standby ended — microphone off",
}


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
    st = vsub.add_parser("standby", help="Wait for a wake phrase until you stop it (V5).")
    st.add_argument(
        "--seconds",
        type=float,
        default=None,
        help="Stop by itself after this many seconds (required without a terminal).",
    )
    wake = vsub.add_parser("wake", help="Change wake-word settings; never opens the microphone.")
    wsub = wake.add_subparsers(dest="wake_command", required=True)
    wsub.add_parser("list", help="Show the wake phrases.")
    wsub.add_parser("on", help="Allow wake-word standby.")
    wsub.add_parser("off", help="Forbid wake-word standby.")
    for name, text in (
        ("enable", "Turn one phrase on."),
        ("disable", "Turn one phrase off."),
        ("remove", "Delete a phrase you added."),
    ):
        wsub.add_parser(name, help=text).add_argument("name")
    ad = wsub.add_parser("add", help="Add a phrase; it stays off until you enable it.")
    ad.add_argument("name", help="Short name, such as hey_friend.")
    ad.add_argument("--text", help="The phrase in English letters; default: the name.")
    ad.add_argument(
        "--sounds",
        action="append",
        help="ARPAbet sounds, such as 'HH EY1 F R EH1 N D'. Repeat for more pronunciations. "
        "Not needed for English words.",
    )
    ad.add_argument("--threshold", type=float, default=0.1, help="Higher is stricter.")
    sp = vsub.add_parser("say", help="Speak text offline; press Enter to stop.")
    sp.add_argument("--text-stdin", action="store_true", help="Read the text from stdin.")


def _notice(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _keys_pressed() -> str:
    """Return the keys typed so far without blocking, so time limits and errors still work."""
    if sys.platform != "win32" or not _interactive():
        return ""
    import msvcrt

    keys = ""
    while msvcrt.kbhit():
        key = msvcrt.getwch()
        if key == "\x03":
            raise KeyboardInterrupt
        keys += key
    return keys


def _enter_pressed() -> bool:
    return any(key in "\r\n" for key in _keys_pressed())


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
            _notice("SAM cannot answer yet: no AI model is ready. See: sam chat status")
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


def _wake(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    command = str(args.wake_command)
    saved = app.config.get("voice", {}).get("wake", {}).get("phrases", {})
    if command in ("on", "off"):
        app.save_wake_config({"enabled": command == "on"})
    elif command == "add":
        text = (args.text or args.name.replace("_", " ")).strip()
        sounds = args.sounds
        if not sounds:
            models = app.paths.data_dir / "models" / "voice" / "wake"
            try:
                found = look_up_sounds(text, models)
            except FileNotFoundError:
                found = None
            if found is None:
                raise VoiceInputError(
                    f"SAM does not know how '{text}' sounds. Spell it with --sounds; "
                    "see docs/V5_WAKE_WORD_DESIGN.md."
                )
            sounds = [found]
        sounds = [" ".join(s.upper().split()) for s in sounds]
        app.save_wake_config(
            {"phrases": add_phrase(saved, args.name, text, sounds, args.threshold)}
        )
    elif command == "remove":
        app.save_wake_config({"phrases": remove_phrase(saved, args.name)})
    elif command in ("enable", "disable"):
        app.save_wake_config(
            {"phrases": set_phrase_enabled(saved, args.name, command == "enable")}
        )
    return {"ok": True} | app.wake_status()


def _run_standby(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    """Run standby on a worker thread while this one watches the keyboard."""
    if args.seconds is not None and not 1 <= args.seconds <= 86_400:
        raise VoiceInputError("--seconds must be between 1 and 86400.")
    if not _interactive() and args.seconds is None:
        raise VoiceInputError("Without a terminal, --seconds is required to limit standby.")
    activations = 0
    failure: list[BaseException] = []

    def on_change(state: ActivationState) -> None:
        nonlocal activations
        activations += state is ActivationState.WAKE_DETECTED
        if state in _STATE_TEXT:
            _notice(_STATE_TEXT[state])

    def warn(text: str) -> None:
        _notice(f"Warning: {text}")

    def said(text: str) -> None:
        _notice(f"SAM: {text}")
        if command := ready_to_paste(text):
            _notice(f"     Copy this into another terminal: {command}")

    def reply(heard: Transcript) -> str | SpokenAnswer | None:
        _notice(f"You said: {heard.text}")
        answer: str | SpokenAnswer | None = app.quiet_answer(heard)
        if answer is not None:
            pass  # Comes first: it must work without a model, too.
        elif app.text_handler is not None:
            answer = app.submit_text(heard.text, source="wake_word")
        else:
            answer = app.answer_aloud(
                heard, on_sentence=said, on_problem=warn
            )
        if answer is None:
            answer = _NO_ANSWER[heard.language]
        if isinstance(answer, str):
            said(answer)
        return answer

    session = app.create_standby(reply=reply, on_change=on_change, on_problem=warn)

    def work() -> None:
        try:
            session.run()
        except BaseException as exc:  # Shown by the main thread below.
            failure.append(exc)

    say = ", ".join(p["say"] for p in app.wake_status()["phrases"] if p["enabled"])
    if problem := app.open_avatar():
        warn(problem)
    keys = "M = mute, C = cancel, Q = quit"
    if app.avatar is not None and app.avatar.is_open:
        keys += ", V = hide or show the avatar"
    _notice(f"Wake phrases: {say}. Keys: {keys}.")
    started = time.monotonic()
    worker = threading.Thread(target=work, name="sam-voice-standby", daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            for key in _keys_pressed().lower():
                if key == "m":
                    session.unmute() if session.muted else session.mute()
                elif key == "c":
                    session.cancel()
                elif key == "q":
                    session.stop()
                elif key == "v" and (problem := app.toggle_avatar()):
                    warn(problem)
            if args.seconds and time.monotonic() - started >= args.seconds:
                session.stop()
            worker.join(_KEY_POLL_S)
    finally:
        session.stop()  # Closes the microphone before anything else, also on Ctrl+C.
        worker.join()
    if failure:
        raise failure[0]
    return {
        "ok": True,
        "activations": activations,
        "seconds": round(time.monotonic() - started, 1),
    }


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
            payload = _require_voice(app).status() | {"wake_word": app.wake_status()}
            title = "SAM Voice Status"
        elif command == "wake":
            payload, title = _wake(app, args), "Wake Word"
        elif command == "standby":
            payload, title = _run_standby(app, args), "Standby"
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
