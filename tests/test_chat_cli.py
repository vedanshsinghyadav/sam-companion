"""V6.8 and V6.9: settings, app wiring, `sam chat`, and answers in standby."""

from __future__ import annotations

import copy
import io
import json
import logging
import sys
from pathlib import Path
from typing import Any

import pytest

import sam.core.app as app_module
from conversation_fakes import SECRET, FakeModel
from sam.cli.main import main
from sam.conversation.errors import (
    ConversationInputError,
    ModelError,
    ModelUnavailableError,
)
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, ConfigManager, validate_config
from sam.voice.activation import ActivationState
from sam.voice.interfaces import Transcript


@pytest.fixture()
def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    """Put a scripted model behind the real app and engine."""
    fake = FakeModel("Hello ", name="fake")
    create = app_module.create_engine

    def build(*args: Any, **kwargs: Any) -> Any:
        engine = create(*args, **kwargs)
        engine.models = [fake]
        return engine

    monkeypatch.setattr(app_module, "create_engine", build)
    return fake


def _run(root: Path, *command: str) -> int:
    return main(["--root", str(root), *command])


def _stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text.encode())))


# Settings


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("context_tokens", 100),
        ("context_tokens", 4096.5),
        ("max_reply_tokens", 4000),
        ("temperature", "hot"),
        ("models", ["../evil"]),
        ("models", "gemma"),
        ("own_server", {"url": "http://example.com:80", "model": "m"}),
        ("own_server", {"url": "http://127.0.0.1.evil.com:80", "model": "m"}),
        ("own_server", {"url": "https://127.0.0.1:80", "model": "m"}),
        ("own_server", {"url": "http://127.0.0.1:80"}),
        ("own_server", {"url": "http://127.0.0.1:99999", "model": "m"}),
        ("own_server", {"url": "http://127.0.0.1:0", "model": "m"}),
        ("own_server", {"url": "http://127.0.0.1:11434", "model": "gpt-oss:120b-cloud"}),
        ("own_server", {"url": "http://127.0.0.1:80", "model": "m", "api_key": "x"}),
        ("use_memory", "yes"),
        ("barge_in", "always"),
        ("barge_in", ["off"]),
        ("follow_up_seconds", 1000),
        ("session_idle_minutes", 0),
    ],
)
def test_bad_settings_are_refused(key: str, value: Any) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["conversation"][key] = value
    assert validate_config(config)


def test_good_settings_and_older_files_are_accepted() -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["conversation"] |= {
        "own_server": {"url": "http://localhost:11434", "model": "gemma4:e4b"},
        "models": [],
        "barge_in": "speech",
    }
    assert validate_config(config) == []
    del config["conversation"], config["modules"]["conversation"]
    assert validate_config(config) == []


def test_a_mistake_in_the_file_never_turns_private_choices_back_on(tmp_path: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["conversation"] |= {"use_memory": False, "temperature": 9}
    config["modules"]["conversation"]["enabled"] = False
    config["modules"]["memory"]["enabled"] = False
    (tmp_path / "local_config.json").write_text(json.dumps(config), encoding="utf-8")
    loaded = ConfigManager(tmp_path / "local_config.json").load(recover=True)
    assert loaded.recovered
    assert loaded.config["conversation"]["use_memory"] is False
    assert loaded.config["conversation"]["temperature"] == 0.7
    assert loaded.config["modules"]["conversation"]["enabled"] is False
    assert loaded.config["modules"]["memory"]["enabled"] is False
    assert loaded.config["modules"]["voice"]["enabled"] is True


# The app


def test_turning_memory_off_also_counts_for_conversations(tmp_path: Path) -> None:
    app = SamApp(root=tmp_path)
    app.start()
    assert app.conversation_status()["memory"] == "not_set_up"
    app.set_module_enabled("memory", False)
    assert app.conversation_status()["memory"] == "off"
    app.shutdown()


def test_sam_starts_even_if_the_conversation_engine_cannot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise ConversationInputError("Bad address.")

    monkeypatch.setattr(app_module, "create_engine", broken)
    app = SamApp(root=tmp_path)
    assert app.start()["ok"] is True
    assert app.conversation is None
    assert "Conversation is off: Bad address." in app.startup_warnings
    app.shutdown()


def test_starting_sam_starts_no_model_and_creates_no_memory(tmp_path: Path) -> None:
    app = SamApp(root=tmp_path)
    app.start()
    engine = app.conversation
    assert engine is not None
    assert not any(m.is_loaded for m in engine.models)  # type: ignore[attr-defined]
    status = app.conversation_status()
    assert (status["ready"], status["memory"]) == (False, "not_set_up")
    assert "not installed" in status["models"][0]["problem"]
    assert app.health()["ok"] is True
    app.shutdown()
    assert not (tmp_path / "data" / "memory").exists()


def test_the_users_own_server_comes_first(tmp_path: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["conversation"]["own_server"] = {"url": "http://127.0.0.1:9", "model": "mine"}
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "local_config.json").write_text(json.dumps(config), encoding="utf-8")
    app = SamApp(root=tmp_path)
    app.start()
    assert [m.name for m in app.conversation.models] == ["mine", "gemma-4-e4b"]
    app.shutdown()


def test_gaming_mode_starts_no_model(tmp_path: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["modes"]["resource_mode"] = "gaming_focus"
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "local_config.json").write_text(json.dumps(config), encoding="utf-8")
    app = SamApp(root=tmp_path)
    app.start()
    assert "Gaming mode" in app.conversation_status()["models"][0]["problem"]
    with pytest.raises(ModelUnavailableError, match="Gaming mode"):
        app.conversation.models[0]._start()  # type: ignore[union-attr,attr-defined]
    app.shutdown()


def test_turning_the_module_off(tmp_path: Path, model: FakeModel) -> None:
    app = SamApp(root=tmp_path)
    app.start()
    app.set_module_enabled("conversation", False)
    assert app.conversation is None
    assert app.submit_text("hi there", source="voice") is None
    assert app.conversation_status() == {"enabled": False, "ready": False}
    app.shutdown()
    assert _run(tmp_path, "chat", "--text-stdin") == 1


def test_without_a_verified_personality_there_is_no_conversation(tmp_path: Path) -> None:
    from sam.personality.loader import PersonalityLoader

    app = SamApp(root=tmp_path, personality_loader=PersonalityLoader(tmp_path / "missing.json"))
    app.start()
    assert app.safe_mode
    assert app.conversation is None
    app.shutdown()


def test_submit_text_answers_and_remembers_the_conversation(
    tmp_path: Path, model: FakeModel
) -> None:
    app = SamApp(root=tmp_path)
    app.start()
    assert app.submit_text("Explain binary search.", source="voice") == "Hello "
    app.submit_text("Give an example.", source="voice")
    assert len(model.turns) == 3
    app.shutdown()
    assert model.unloads == 1
    app.start()
    app.submit_text("Tell me a joke", source="voice")
    assert len(model.turns) == 1, "a conversation never survives a restart"
    app.shutdown()


# Answers aloud


def _heard(text: str) -> Transcript:
    return Transcript(text, "hi", 0.9, 1.0, 0.1, "ears")


@pytest.mark.parametrize(
    ("answer", "spoken"),
    [
        (["One. ", "Two."], ["One.", "Two."]),
        (ModelUnavailableError("Not running."), ["मैंने सुन लिया, लेकिन मैं अभी जवाब नहीं दे सकती।"]),
        (["One. Tw", ModelError("broke")], ["One."]),
    ],
)
def test_failures_become_a_spoken_excuse(
    tmp_path: Path, model: FakeModel, answer: Any, spoken: list[str]
) -> None:
    model.answers = [answer]
    app = SamApp(root=tmp_path)
    app.start()
    shown: list[str] = []
    problems: list[str] = []
    reply = app.answer_aloud(
        _heard("mera laptop slow kyun hai"), on_sentence=shown.append, on_problem=problems.append
    )
    assert reply is not None
    assert list(reply.sentences()) == shown == spoken
    reply.close(spoken, complete=True)
    assert bool(problems) == (spoken != ["One.", "Two."])
    app.shutdown()


def test_spoken_answers_ask_for_devanagari_and_keep_what_was_heard(
    tmp_path: Path, model: FakeModel
) -> None:
    model.answers = ["One. Two."]
    app = SamApp(root=tmp_path)
    app.start()
    options: dict[str, Any] = {"on_sentence": lambda _t: None, "on_problem": lambda _t: None}
    reply = app.answer_aloud(_heard("mera laptop slow kyun hai"), **options)
    assert reply is not None
    list(reply.sentences())
    reply.close(["One."], complete=False)
    assert "Devanagari" in model.system
    assert "spoken aloud" in model.system
    app.answer_aloud(_heard("ek joke sunao"), **options).close([], complete=False)
    assert ("assistant", "One. …") in model.turns
    assert app.answer_aloud(_heard("?!"), **options) is None
    app.shutdown()


# The command


def test_status_explains_what_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, "--json", "chat", "status") == 0
    status = json.loads(capsys.readouterr().out)
    assert status["ready"] is False
    assert "Missing" in status["models"][0]["problem"]


def test_one_message_from_stdin(
    tmp_path: Path,
    model: FakeModel,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _stdin(monkeypatch, SECRET + " ki baat batao")
    model.answers = [SECRET]
    with caplog.at_level(logging.DEBUG):
        assert _run(tmp_path, "--json", "chat", "--text-stdin") == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {"ok": True, "text": SECRET, "model": "fake"}
    assert model.unloads == 1
    written = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert SECRET.encode() not in written
    assert SECRET not in caplog.text


@pytest.mark.parametrize("command", [["chat"], ["chat", "--text-stdin"]])
def test_without_a_terminal_or_text_it_explains(
    tmp_path: Path, model: FakeModel, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    _stdin(monkeypatch, "")
    assert _run(tmp_path, *command) == 1


def test_a_typed_conversation(
    tmp_path: Path,
    model: FakeModel,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    typed = ["Explain binary search.", "", "Give an example.", "/new", "Give an example.",
             "/help", "tell me a joke", "/quit"]  # fmt: skip
    model.answers = ["A.", "B.", ModelError("The model broke.")]
    monkeypatch.setattr("builtins.input", lambda _prompt="": typed.pop(0))
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda _s: True})())
    assert _run(tmp_path, "chat") == 0
    shown = capsys.readouterr()
    assert [s in shown.out for s in ("SAM: A.", "SAM: B.", "About what?")] == [True] * 3
    assert "The model broke." in shown.err
    assert typed == []


def test_ctrl_c_stops_the_answer_but_not_the_chat(
    tmp_path: Path, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    typed = ["Tell me a story", "Tell me a joke", "/quit"]
    monkeypatch.setattr("builtins.input", lambda _prompt="": typed.pop(0))
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda _s: True})())
    from sam.conversation.reply import Reply

    read = Reply.__iter__
    pressed: list[bool] = []

    def interrupted(self: Reply) -> Any:
        for piece in read(self):
            yield piece
            if not pressed:
                pressed.append(True)
                raise KeyboardInterrupt

    monkeypatch.setattr(Reply, "__iter__", interrupted)
    assert _run(tmp_path, "chat") == 0
    assert len(model.seen) == 2


def test_the_model_is_loaded_when_standby_begins_and_woken_at_a_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks: dict[str, Any] = {}
    monkeypatch.setattr(app_module, "create_voice_manager", lambda *_: object())
    monkeypatch.setattr(app_module, "create_standby", lambda *_args, **kw: hooks.update(kw))
    app = SamApp(root=tmp_path)
    app.start()
    calls: list[Any] = []
    engine = app.conversation
    assert engine is not None
    monkeypatch.setattr(engine, "prepare", lambda: calls.append("prepare"))
    monkeypatch.setattr(engine, "warm_up", calls.append)
    app.config["voice"]["wake"]["enabled"] = True
    app.create_standby(
        reply=lambda _heard: None, on_change=lambda _state: None, on_problem=lambda _text: None
    )
    hooks["on_change"](ActivationState.STANDBY)
    hooks["on_change"](ActivationState.LISTENING)
    assert calls == ["prepare"]
    hooks["on_pause"]()
    assert calls[1:] == [app._voice_session], "the same conversation as the answers"
    app.shutdown()
