"""Adapter for a language model served on this computer.

It speaks the common chat format of llama.cpp's `llama-server`, Ollama, and LM Studio, so
the user may choose any of them. It connects only to this computer and ignores proxy settings
on purpose. What the user's own server does with the text is up to that server: Ollama, for
example, sends it to the internet for its cloud models, so the settings refuse those names.
"""

from __future__ import annotations

import base64
import json
import socket
from collections.abc import Iterator, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from sam.conversation.errors import (
    ConversationInputError,
    ModelError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from sam.conversation.interfaces import Cancellation, GenerationLimits, Message

if TYPE_CHECKING:
    import http.client

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_LINE = 1_000_000
_CONNECT_S = 1.0  # On the same computer; Windows would otherwise retry for two seconds.
_CHECK_TIMEOUT_S = 2.0
_NOT_RUNNING = "The local AI model is not running."


def local_address(url: str) -> tuple[str, int]:
    """Return host and port of a plain HTTP address on this computer, or refuse it."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if host not in LOOPBACK or port is None or parts.scheme != "http" or parts.username:
        raise ConversationInputError(
            "The model address must be on this computer, such as http://127.0.0.1:8080."
        )
    # Not `localhost`: Windows may try IPv6 first and lose two seconds on every request.
    return ("127.0.0.1" if host == "localhost" else host), port


class LocalServerModel:
    """Streams answers from a local server. It never starts or downloads anything."""

    is_local = True

    def __init__(
        self, url: str, model: str, *, key: str = "", extra: dict[str, Any] | None = None
    ) -> None:
        self._host, self._port = local_address(url)
        self.name = model
        self._key = key
        self._extra = extra or {}

    def _connect(self, timeout_s: float) -> http.client.HTTPConnection:
        import http.client  # Not at the top: it makes every start of SAM slower.

        connection = http.client.HTTPConnection(self._host, self._port, timeout=_CONNECT_S)
        try:
            connection.connect()
            connection.sock.settimeout(timeout_s)
        except OSError:
            connection.close()
            raise ModelUnavailableError(_NOT_RUNNING) from None
        return connection

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        return headers | {"Authorization": f"Bearer {self._key}"} if self._key else headers

    def problem(self) -> str | None:
        import http.client

        try:
            connection = self._connect(_CHECK_TIMEOUT_S)
        except ModelUnavailableError as exc:
            return str(exc)
        try:
            connection.request("GET", "/v1/models", headers=self._headers())
            response = connection.getresponse()
            if response.status != 200:
                return f"The local AI server is not ready (HTTP {response.status})."
            listed = json.loads(response.read(_MAX_LINE)).get("data") or []
            names = {str(item.get("id", "")) for item in listed}
        except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError):
            return "The local AI server gave an answer that SAM does not understand."
        finally:
            connection.close()
        if names and not names & {self.name, f"{self.name}:latest"}:
            return f"The local AI server does not have the model '{self.name}'."
        return None

    def stream(
        self, messages: Sequence[Message], limits: GenerationLimits, cancelled: Cancellation
    ) -> Iterator[str]:
        import http.client

        body = {
            "model": self.name,
            "messages": [{"role": m.role, "content": _content(m)} for m in messages],
            "max_tokens": limits.max_tokens,
            "temperature": limits.temperature,
            "stream": True,
        } | self._extra
        connection = self._connect(limits.timeout_s)
        wire = connection.sock

        def hang_up() -> None:  # Ends a read that is waiting; the server then stops working.
            with suppress(OSError):
                wire.shutdown(socket.SHUT_RDWR)

        cancelled.on_cancel(hang_up)
        try:
            connection.request(
                "POST", "/v1/chat/completions", json.dumps(body).encode(), self._headers()
            )
            response = connection.getresponse()
            if response.status != 200:
                # The server's own message is left out: it may repeat the conversation.
                raise ModelUnavailableError(
                    f"The local AI server refused the request (HTTP {response.status})."
                )
            yield from _read_events(response)
        except TimeoutError:
            if not cancelled:
                raise ModelTimeoutError("The local AI model stopped responding.") from None
        except (OSError, http.client.HTTPException, ValueError):
            # `from None`: some of these errors repeat the received text.
            if not cancelled:
                raise ModelError("The connection to the local AI model broke.") from None
        finally:
            cancelled.on_cancel(None)
            connection.close()

    def prepare(self) -> None:
        """The server loads its model by itself."""

    def unload(self) -> None:
        """The server belongs to the user, so SAM does not stop it."""


def _content(message: Message) -> str | list[dict[str, Any]]:
    """Text, or a picture with text. The picture itself is sent, never an address: the server
    would fetch an address from the internet, even with `--offline`."""
    if not message.picture:
        return message.text
    if not message.picture.startswith(b"\xff\xd8\xff"):
        raise ConversationInputError("Only a JPEG picture made by SAM can be sent to the model.")
    data = base64.b64encode(message.picture).decode("ascii")
    return [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}},
        {"type": "text", "text": message.text},
    ]


def _read_events(response: http.client.HTTPResponse) -> Iterator[str]:
    """Yield the text pieces of a server-sent event stream."""
    ended = False
    while line := response.readline(_MAX_LINE):
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            return
        event = json.loads(data)
        if not isinstance(event, dict) or "error" in event:
            raise ModelError("The local AI model reported an error.")
        for choice in event.get("choices") or []:
            piece = (choice.get("delta") or {}).get("content")
            if isinstance(piece, str) and piece:
                yield piece
            ended = ended or bool(choice.get("finish_reason"))
    if not ended:
        raise ModelError("The local AI model stopped in the middle of an answer.")
