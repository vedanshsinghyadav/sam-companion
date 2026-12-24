"""A scripted language model and a small local HTTP server, so tests need no real model."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from sam.conversation.interfaces import Cancellation, GenerationLimits, Message

SECRET = "PRIVATE_CONVERSATION_WORDS"


class FakeModel:
    """Answers with `answers` in order (the last one repeats) and records what it was given."""

    is_local = True

    def __init__(self, *answers: Any, name: str = "fake") -> None:
        self.name = name
        self.answers = list(answers) or ["Okay."]
        self.seen: list[list[Message]] = []
        self.limits: list[GenerationLimits] = []
        self.trouble: str | None = None
        self.hold: threading.Event | None = None  # Blocks after the first piece.
        self.waiting = threading.Event()
        self.unloads = 0
        self.prepared = 0
        self.ended = 0

    def problem(self) -> str | None:
        return self.trouble

    def stream(
        self, messages: Sequence[Message], limits: GenerationLimits, cancelled: Cancellation
    ) -> Iterator[str]:
        self.seen.append(list(messages))
        self.limits.append(limits)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        try:
            if isinstance(answer, Exception):
                raise answer
            pieces = answer if isinstance(answer, list) else [answer]
            for index, piece in enumerate(pieces):
                if isinstance(piece, Exception):
                    raise piece
                yield piece
                if index == 0 and self.hold is not None:
                    cancelled.on_cancel(self.hold.set)
                    self.waiting.set()
                    self.hold.wait(5)
                if cancelled:
                    return
        finally:
            self.ended += 1

    def prepare(self) -> None:
        self.prepared += 1

    def unload(self) -> None:
        self.unloads += 1

    @property
    def system(self) -> str:
        """The instructions of the latest request."""
        return self.seen[-1][0].text

    @property
    def turns(self) -> list[tuple[str, str]]:
        """The conversation part of the latest request, without the added language rule."""
        return [(m.role, m.text.split("\n\n(Reply in ")[0]) for m in self.seen[-1][1:]]


def event(text: str | None, finish: str | None = None) -> bytes:
    choice = {"delta": {} if text is None else {"content": text}, "finish_reason": finish}
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n"


class FakeServer:
    """Serves `/v1/models` and a scripted chat stream on a free loopback port."""

    def __init__(self) -> None:
        self.models = ["m"]
        self.status = 200
        self.chunks: list[Any] = [event("Hel"), event("lo"), event(None, "stop"), b"data: [DONE]\n"]
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.hung_up = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def _head(self) -> None:
                self.send_response(outer.status)
                self.send_header("Connection", "close")
                self.end_headers()

            def do_GET(self) -> None:
                self._head()
                self.wfile.write(json.dumps({"data": [{"id": m} for m in outer.models]}).encode())

            def do_POST(self) -> None:
                size = int(self.headers["Content-Length"])
                outer.requests.append(json.loads(self.rfile.read(size)))
                outer.headers.append(dict(self.headers))
                self._head()
                try:
                    for chunk in outer.chunks:
                        if isinstance(chunk, threading.Event):
                            # Wait like a busy model, until the client hangs up.
                            self.connection.settimeout(5)
                            if self.connection.recv(1) == b"":
                                outer.hung_up.set()
                            return
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except OSError:
                    outer.hung_up.set()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
