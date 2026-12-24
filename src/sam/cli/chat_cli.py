"""`sam chat`: talk to SAM by typing (SAM V6).

Privacy rules: the conversation exists only while the program runs. Messages come from a
prompt or stdin, never from the command line, because command lines end up in shell history.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Any

from sam.cli.memory_cli import _read_stdin_utf8
from sam.conversation import ConversationEngine
from sam.conversation.errors import ConversationError, ConversationInputError
from sam.conversation.session import Session
from sam.core.app import SamApp

EmitFn = Callable[..., None]
_HELP = "Type a message. /new starts over, /quit ends, Ctrl+C stops an answer."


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
        try:
            for piece in reply:
                if show:
                    print(piece, end="", flush=True)
        except KeyboardInterrupt:
            reply.cancel()
        if show:
            print()
    return reply


def _talk(engine: ConversationEngine) -> None:
    session = engine.new_session()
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
        elif text in ("/help", "/?"):
            _notice(_HELP)
        elif text:
            print("SAM: ", end="", flush=True)
            try:
                _answer(engine, session, text, show=True)
            except ConversationError as exc:
                _notice(f"\n{exc}")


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
        _talk(engine)
        return 0
    finally:
        app.shutdown()
