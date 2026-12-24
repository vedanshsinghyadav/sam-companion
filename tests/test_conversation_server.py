"""V6.1 and V6.8: the adapter for a model served on this computer."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from conversation_fakes import SECRET, FakeServer, event
from sam.conversation.errors import (
    ConversationInputError,
    ModelError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from sam.conversation.interfaces import Cancellation, ChatModel, GenerationLimits, Message
from sam.conversation.local_server import LocalServerModel, local_address

ASK = [Message("system", "Be kind."), Message("user", "नमस्ते")]


@pytest.fixture()
def server() -> Iterator[FakeServer]:
    running = FakeServer()
    yield running
    running.close()


def _stream(server: FakeServer, *, timeout_s: float = 5, **options: Any) -> list[str]:
    model = LocalServerModel(server.url, "m", **options)
    return list(model.stream(ASK, GenerationLimits(timeout_s=timeout_s), Cancellation()))


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:80",
        "http://192.168.1.5:8080",
        "http://0.0.0.0:8080",
        "http://127.0.0.1.evil.com:80",
        "http://127.0.0.1@evil.com:80",
        "http://user:pass@127.0.0.1:80",
        "https://127.0.0.1:443",
        "file:///c:/x",
        "http://127.0.0.1",
        "http://127.0.0.1:99999",
        "http://[bad",
        "",
    ],
)
def test_only_addresses_on_this_computer_are_accepted(url: str) -> None:
    with pytest.raises(ConversationInputError, match="must be on this computer"):
        local_address(url)


def test_loopback_addresses() -> None:
    assert local_address("http://localhost:11434/v1") == ("127.0.0.1", 11434)
    assert local_address("http://[::1]:80") == ("::1", 80)


def test_text_is_streamed_and_the_request_is_complete(server: FakeServer) -> None:
    assert _stream(server, key="k", extra={"cache_prompt": True}) == ["Hel", "lo"]
    sent = server.requests[0]
    assert sent["messages"][1] == {"role": "user", "content": "नमस्ते"}
    assert (sent["stream"], sent["max_tokens"], sent["cache_prompt"]) == (True, 320, True)
    assert server.headers[0]["Authorization"] == "Bearer k"
    assert isinstance(LocalServerModel(server.url, "m"), ChatModel)


def test_proxy_settings_are_ignored(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    assert _stream(server) == ["Hel", "lo"]


@pytest.mark.parametrize(
    ("chunks", "error"),
    [
        ([event("a")], "in the middle"),
        ([b"data: not json " + SECRET.encode() + b"\n"], "connection"),
        ([b'data: {"error": {"message": "' + SECRET.encode() + b'"}}\n'], "reported an error"),
        ([b"data: [1]\n"], "reported an error"),
    ],
)
def test_broken_streams_are_reported_without_their_text(
    server: FakeServer, chunks: list[bytes], error: str
) -> None:
    server.chunks = chunks
    with pytest.raises(ModelError, match=error) as caught:
        _stream(server)
    assert SECRET not in str(caught.value)
    assert caught.value.__cause__ is None


def test_comments_and_empty_events_are_skipped(server: FakeServer) -> None:
    server.chunks = [
        b": keep-alive\n\n", b'data: {"choices": []}\n\n', event(""), event("ok", "stop"),
    ]
    assert _stream(server) == ["ok"]


def test_a_refused_request_lets_another_model_try(server: FakeServer) -> None:
    server.status = 503
    with pytest.raises(ModelUnavailableError, match="HTTP 503"):
        _stream(server)


def test_a_stalled_model_times_out(server: FakeServer) -> None:
    server.chunks = [event("a"), threading.Event()]
    with pytest.raises(ModelTimeoutError):
        _stream(server, timeout_s=0.3)
    assert server.hung_up.wait(5)


def test_cancelling_hangs_up_at_once(server: FakeServer) -> None:
    server.chunks = [event("a"), threading.Event()]
    cancelled = Cancellation()
    pieces = LocalServerModel(server.url, "m").stream(ASK, GenerationLimits(), cancelled)
    assert next(pieces) == "a"
    threading.Timer(0.2, cancelled.cancel).start()
    started = time.monotonic()
    assert list(pieces) == []
    assert time.monotonic() - started < 2
    assert server.hung_up.wait(5)


def test_problem_explains_what_is_missing(server: FakeServer) -> None:
    assert LocalServerModel(server.url, "m").problem() is None
    server.models = ["m:latest"]
    assert LocalServerModel(server.url, "m").problem() is None
    server.models = ["other"]
    assert "does not have the model 'm'" in str(LocalServerModel(server.url, "m").problem())
    server.status = 503
    assert "HTTP 503" in str(LocalServerModel(server.url, "m").problem())


def test_a_server_that_is_not_running() -> None:
    stopped = FakeServer()
    stopped.close()
    model = LocalServerModel(stopped.url, "m")
    assert model.problem() == "The local AI model is not running."
    with pytest.raises(ModelUnavailableError):
        list(model.stream(ASK, GenerationLimits(), Cancellation()))
