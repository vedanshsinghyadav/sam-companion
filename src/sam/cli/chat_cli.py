"""`sam chat`: talk to SAM by typing (SAM V6).

Privacy rules: the conversation exists only while the program runs. Messages come from a
prompt or stdin, never from the command line, because command lines end up in shell history.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Any

from sam.avatar.expressions import AvatarState
from sam.cli.hints import ready_to_paste
from sam.cli.memory_cli import _read_stdin_utf8
from sam.cli.pc_cli import handle_chat_line
from sam.conversation import ConversationEngine
from sam.conversation.errors import ConversationError, ConversationInputError
from sam.conversation.reply import Reply
from sam.conversation.session import Session
from sam.core.app import SamApp

EmitFn = Callable[..., None]
_HELP = (
    "Type a message. /new starts over, /mode NAME changes the mode, /mood shows what I "
    "noticed, /avatar hides or shows my face, /pc ACTION works on the PC, /quit ends, "
    "Ctrl+C stops an answer."
)


def add_chat_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam chat` to the main CLI parser."""
    chat = sub.add_parser("chat", help="Talk to SAM by typing (V6).")
    chat.add_argument("--text-stdin", action="store_true", help="Answer one message from stdin.")
    chat.add_argument(
        "chat_command",
        nargs="?",
        choices=("status",),
        help="Show whether an AI model is ready, without starting it.",
    )


def _notice(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _answer(engine: ConversationEngine, session: Session, text: str, *, show: bool) -> Any:
    """Stream one answer. Ctrl+C stops the answer and keeps the conversation."""
    with engine.ask(session, text) as reply:
        _show(reply, show=show)
    return reply


def _show(
    reply: Reply, *, show: bool = True, on_first: Callable[[], None] = lambda: None
) -> None:
    """Print an answer while it is being written. `on_first` runs with the first words."""
    try:
        for number, piece in enumerate(reply):
            if not number:
                on_first()
            if show:
                print(piece, end="", flush=True)
    except KeyboardInterrupt:
        reply.cancel()
    if show:
        print()
        if command := ready_to_paste(reply.text):
            _notice(f"Copy this into another terminal: {command}")


def _change_mode(engine: ConversationEngine, session: Session, name: str) -> str:
    """Change the mode of this conversation, or list the modes."""
    wanted = "_".join(name.lower().split())
    if wanted in engine.modes:
        session.mode = wanted
        return f"Mode: {engine.modes[wanted].title}, for this conversation."
    return f"Mode: {engine.mode_of(session).title}. You can choose: {', '.join(engine.modes)}."


def _describe_mood(engine: ConversationEngine, session: Session) -> str:
    """Say what was noticed in the newest message, so that it is never hidden."""
    if not engine.settings.companion.notice_feelings:
        return "Noticing feelings is turned off."
    cues = session.mood.reading.cues
    if not cues:
        return "I noticed no special mood in your last message."
    heard = " and ".join(
        f"{cue.feeling.value} ({'you said so' if cue.confidence == 3 else 'only a guess'})"
        for cue in cues
    )
    return f"In your last message I noticed: {heard}. It is not saved."


def _answer_with_face(app: SamApp, engine: ConversationEngine, session: Session, text: str) -> None:
    """Answer while the avatar, if there is one, thinks and then shows the mood."""
    print("SAM: ", end="", flush=True)
    try:
        with engine.ask(session, text) as reply:
            app.show_mood(session, AvatarState.THINKING)
            _show(reply, on_first=lambda: app.show_mood(session, AvatarState.SPEAKING))
    except ConversationError as exc:
        _notice(f"\n{exc}")
    finally:
        if app.avatar is not None:
            app.avatar.show_state(AvatarState.IDLE)


def _talk(app: SamApp, engine: ConversationEngine) -> None:
    session = engine.new_session()
    if problem := app.open_avatar():
        _notice(f"Warning: {problem}")
    engine.prepare()  # The model loads while the user reads and types.
    _notice(_HELP)
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            _notice("")
            return
        if text in ("/quit", "/exit"):
            return
        if text == "/new":
            session.clear()
            _notice("A new conversation.")
        elif text.split(" ")[0] == "/mode":
            _notice(_change_mode(engine, session, text[5:].strip()))
        elif text == "/mood":
            _notice(_describe_mood(engine, session))
        elif text == "/avatar":
            _notice(app.toggle_avatar() or "Done.")
        elif text.split(" ")[0] == "/pc":
            handle_chat_line(app, text[3:].strip())
        elif text in ("/help", "/?"):
            _notice(_HELP)
        elif text:
            _answer_with_face(app, engine, session, text)


def handle_chat_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run `sam chat`."""
    app.start()
    try:
        for warning in app.startup_warnings:
            _notice(f"Warning: {warning}")
        if args.chat_command == "status":
            payload = {"ok": True} | app.conversation_status()
            emit(payload, as_json=bool(args.as_json), title="SAM Chat Status")
            return 0
        engine = app.conversation
        if engine is None:
            raise ConversationError(
                "Conversation is turned off. Turn it on with: sam modules --enable conversation"
            )
        if args.text_stdin:
            show = not args.as_json
            reply = _answer(engine, engine.new_session(), _read_stdin_utf8(), show=show)
            if args.as_json:
                payload = {"ok": True, "text": reply.text, "model": reply.model or None}
                emit(payload, as_json=True, title="SAM")
            return 0
        if not sys.stdin.isatty():
            raise ConversationInputError("Without a terminal, use --text-stdin.")
        _talk(app, engine)
        return 0
    finally:
        app.shutdown()
