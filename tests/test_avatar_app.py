"""The avatar in SAM: settings, commands, chat, and a spoken answer. No window is shown."""

from __future__ import annotations

import copy
import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest

import sam.core.app as app_module
from conversation_fakes import FakeModel
from sam.avatar.animator import Animator
from sam.avatar.avatar import Avatar
from sam.avatar.expressions import AvatarState, Expression
from sam.cli.main import main
from sam.conversation.errors import ModelError
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, ConfigManager, validate_config
from sam.voice.activation import ActivationController
from sam.voice.interfaces import AudioClip
from sam.voice.manager import VoiceManager
from sam.voice.standby import StandbySession, StandbySettings
from voice_fakes import (
    QUIET,
    SPEECH,
    WAKE,
    FakeDetector,
    FakeEngine,
    FakeSpeaker,
    ScriptedMicrophone,
    clip,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the avatar needs Windows")


@pytest.fixture(autouse=True)
def hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "Avatar", partial(Avatar, hidden=True))


@pytest.fixture()
def seen(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Everything the figure was told, in order."""
    told: list[Any] = []
    set_state, feel = Animator.set_state, Animator.feel
    speak, interrupt = Animator.speak, Animator.interrupt

    def note_state(self: Animator, state: AvatarState, *, microphone: bool = False) -> None:
        told.append((state.value, microphone))
        set_state(self, state, microphone=microphone)

    def note_feeling(self: Animator, expression: Expression) -> None:
        told.append(expression)
        feel(self, expression)

    def note_speech(self: Animator, sound: Any) -> None:
        told.append("sound")
        speak(self, sound)

    def note_interruption(self: Animator) -> None:
        told.append("cut off")
        interrupt(self)

    monkeypatch.setattr(Animator, "set_state", note_state)
    monkeypatch.setattr(Animator, "feel", note_feeling)
    monkeypatch.setattr(Animator, "speak", note_speech)
    monkeypatch.setattr(Animator, "interrupt", note_interruption)
    return told


def _write(root: Path, **sections: Any) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    for name, changes in sections.items():
        config[name] |= changes
    (root / "config").mkdir(exist_ok=True)
    (root / "config" / "local_config.json").write_text(json.dumps(config), encoding="utf-8")


def _saved(root: Path) -> dict[str, Any]:
    text = (root / "config" / "local_config.json").read_text(encoding="utf-8")
    return dict(json.loads(text)["avatar"])


def _run(root: Path, *command: str) -> int:
    return main(["--root", str(root), *command])


@pytest.fixture()
def app(tmp_path: Path) -> Iterator[SamApp]:
    _write(tmp_path, avatar={"enabled": True})
    app = SamApp(root=tmp_path)
    app.start()
    yield app
    app.shutdown()


def _wait_for_new_size(window: Any) -> None:
    deadline = time.monotonic() + 5
    while window.placement.height == 360:
        assert time.monotonic() < deadline
        time.sleep(0.01)


# Settings


def test_older_settings_without_the_avatar_still_work(tmp_path: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    del config["avatar"], config["modules"]["avatar"]
    assert validate_config(config) == []
    path = tmp_path / "local_config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    assert ConfigManager(path).load().config["avatar"] == DEFAULT_CONFIG["avatar"]
    assert DEFAULT_CONFIG["avatar"]["enabled"] is False, "off until the user wants it"


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": 1}, {"animation": "yes"}, {"size": 119}, {"size": 1001}, {"size": 300.5},
        {"size": True}, {"size": "300"}, {"position": [1]}, {"position": "1,2"},
        {"position": [1.5, 2]}, {"position": [True, 2]}, {"position": [10**9, 0]},
        {"character": "../secret"}, {"character": ""}, {"character": None}, {"character": "A"},
        {"intensity": "wild"}, {"performance": ["auto"]}, {"script": "x"},
    ],
)  # fmt: skip
def test_wrong_settings_are_refused(change: dict[str, Any]) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["avatar"] |= change
    assert any("avatar" in error for error in validate_config(config))
    assert validate_config(DEFAULT_CONFIG | {"avatar": []})


def test_commands_change_the_settings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for command in (
        ("on",), ("set", "size", "420"), ("set", "position", "10,-20"),
        ("set", "lip_sync", "off"), ("set", "intensity", "subtle"),
        ("set", "performance", "saver"), ("set", "character", "samriddhi"),
    ):  # fmt: skip
        assert _run(tmp_path, "avatar", *command) == 0, command
    saved = _saved(tmp_path)
    assert saved["enabled"] is True and saved["size"] == 420 and saved["position"] == [10, -20]
    assert (saved["lip_sync"], saved["intensity"]) == (False, "subtle")
    assert saved["performance"] == "saver"
    assert _run(tmp_path, "avatar", "set", "position", "auto") == 0
    assert _run(tmp_path, "avatar", "off") == 0
    assert _saved(tmp_path)["position"] is None and _saved(tmp_path)["enabled"] is False
    capsys.readouterr()
    assert _run(tmp_path, "--json", "avatar") == 0
    status = json.loads(capsys.readouterr().out)
    assert status["characters"] == ["samriddhi"] and status["size"] == 420


@pytest.mark.parametrize(
    "command",
    [
        ("set", "size", "big"), ("set", "size", "5"), ("set", "position", "1,x"),
        ("set", "position", "1"), ("set", "animation", "maybe"), ("set", "intensity", "wild"),
        ("set", "character", "nobody"), ("set", "character", "../x"), ("check", "nobody"),
        ("show", "--seconds", "0"),
    ],
)  # fmt: skip
def test_wrong_commands_change_nothing(tmp_path: Path, command: tuple[str, ...]) -> None:
    _write(tmp_path)
    before = _saved(tmp_path)
    assert _run(tmp_path, "avatar", *command) == 1
    assert _saved(tmp_path) == before


def test_show_check_and_demo(tmp_path: Path) -> None:
    assert _run(tmp_path, "avatar", "check", "samriddhi") == 0
    assert _run(tmp_path, "avatar", "show", "--seconds", "0.3") == 0
    assert _run(tmp_path, "avatar", "show", "--demo", "--seconds", "0.3") == 0
    assert not (tmp_path / "config" / "local_config.json").exists(), "looking saves nothing"


# Opening and closing with SAM


def test_nothing_opens_unless_the_user_wants_it(tmp_path: Path) -> None:
    app = SamApp(root=tmp_path)
    app.start()
    assert app.open_avatar() is None
    assert app.avatar is not None and not app.avatar.is_open
    assert not (tmp_path / "data" / "avatar.lock").exists()
    assert app.health()["ok"]
    app.shutdown()


def test_open_and_shut_down(app: SamApp) -> None:
    assert app.open_avatar() is None
    avatar = app.avatar
    assert avatar is not None and avatar.is_open
    assert app.registry.check_health()["avatar"]["ok"] is True
    assert app._avatar_health_check()["shown"] is True
    app.shutdown()
    assert not avatar.is_open


def test_only_one_window_shows_the_avatar(app: SamApp) -> None:
    assert app.open_avatar() is None
    other = SamApp(root=app.paths.root)
    other.start()
    assert "already shown" in str(other.open_avatar())
    app.shutdown()
    assert other.open_avatar() is None, "free again"
    other.shutdown()


def test_gaming_mode_and_the_module_switch_keep_it_away(tmp_path: Path) -> None:
    _write(tmp_path, avatar={"enabled": True}, modes={"resource_mode": "gaming_focus"})
    app = SamApp(root=tmp_path)
    app.start()
    assert "gaming_focus" in str(app.open_avatar())
    app.set_module_enabled("avatar", False)
    assert app.avatar is None and app.open_avatar() is None
    assert "turned off" in str(app.toggle_avatar())
    app.show_mood(app.conversation.new_session())
    app.shutdown()


def test_a_new_place_is_saved_without_undoing_other_changes(app: SamApp) -> None:
    assert app.open_avatar() is None
    window = app.avatar._window
    window._user.PostMessageW(window._handle, 0x020A, 120 << 16, 0)  # The mouse wheel.
    _wait_for_new_size(window)
    other = SamApp(root=app.paths.root)  # Another window changes something meanwhile.
    other.start()
    other.save_avatar_config({"lip_sync": False})
    other.save_companion_config({"intensity": "subtle"})
    other.shutdown()
    app.shutdown()
    saved = _saved(app.paths.root)
    assert saved["size"] == 396 and len(saved["position"]) == 2
    assert saved["lip_sync"] is False
    text = app.paths.local_config_file.read_text(encoding="utf-8")
    assert json.loads(text)["companion"]["intensity"] == "subtle"


def test_an_unmoved_avatar_writes_no_settings(app: SamApp) -> None:
    before = app.paths.local_config_file.read_bytes()
    app.open_avatar()
    app.shutdown()
    assert app.paths.local_config_file.read_bytes() == before
    assert not list((app.paths.root / "backups").rglob("*.bak"))


def test_a_damaged_settings_file_is_not_overwritten(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    path = tmp_path / "config" / "local_config.json"
    path.write_text("{broken", encoding="utf-8")
    app = SamApp(root=tmp_path)
    app.start()
    assert app.open_avatar(if_wanted=False) is None
    window = app.avatar._window
    window._user.PostMessageW(window._handle, 0x020A, 120 << 16, 0)
    _wait_for_new_size(window)
    app.shutdown()
    assert path.read_text(encoding="utf-8") == "{broken"


# Conversations


def _with_model(monkeypatch: pytest.MonkeyPatch, model: FakeModel) -> None:
    create = app_module.create_engine

    def build(*args: Any, **kwargs: Any) -> Any:
        engine = create(*args, **kwargs)
        engine.models = [model]
        return engine

    monkeypatch.setattr(app_module, "create_engine", build)


def _type(monkeypatch: pytest.MonkeyPatch, *lines: str) -> None:
    typed = [*lines, "/quit"]
    monkeypatch.setattr("builtins.input", lambda _prompt="": typed.pop(0))
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda _s: True})())


def test_the_face_in_a_typed_conversation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: list[Any]
) -> None:
    _write(tmp_path, avatar={"enabled": True})
    _with_model(monkeypatch, FakeModel("I'm here.", ModelError("The model broke.")))
    _type(monkeypatch, "I'm so sad", "What is a tree?")
    assert _run(tmp_path, "chat") == 0
    first = [Expression.SAD, ("thinking", False), Expression.SAD, ("speaking", False)]
    assert seen[:5] == [*first, ("idle", False)]
    assert seen[-1] == ("idle", False), "also after a failure"


def test_the_avatar_command_in_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_model(monkeypatch, FakeModel("Okay."))
    _type(monkeypatch, "/avatar", "/avatar", "Hello there")
    assert _run(tmp_path, "chat") == 0
    assert capsys.readouterr().err.count("Done.") == 2


def test_a_broken_avatar_costs_no_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, avatar={"enabled": True, "character": "lost"})
    _with_model(monkeypatch, FakeModel("Okay."))
    _type(monkeypatch, "Hello there")
    assert _run(tmp_path, "chat") == 0
    shown = capsys.readouterr()
    assert "no character 'lost'" in shown.err and "Okay." in shown.out


def test_the_answer_is_the_same_with_and_without_a_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = []
    for enabled in (True, False):
        root = tmp_path / str(enabled)
        root.mkdir()
        _write(root, avatar={"enabled": enabled})
        model = FakeModel("Okay.")
        with monkeypatch.context() as patch:
            _with_model(patch, model)
            _type(patch, "I'm so happy today!")
            assert _run(root, "chat") == 0
        prompts.append((model.system, model.turns))
    assert prompts[0] == prompts[1]


class PacedEngine(FakeEngine):
    """A voice that can speak more slowly, as V7 asks it to for a sad user."""

    def synthesize(self, text: str, *, pace: float = 1.0) -> Iterator[AudioClip]:
        return super().synthesize(text)


def _standby(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The real app, manager, and session with fake sound."""
    mic = ScriptedMicrophone([QUIET, WAKE, *[QUIET] * 5, *[SPEECH] * 10])
    manager = VoiceManager(
        stt=FakeEngine("ears", text="I'm so sad"), tts=PacedEngine("mouth"), microphone=mic,
        speaker=FakeSpeaker(), available_ram_mb=lambda: 4_000.0,
    )  # fmt: skip
    parts: dict[str, Any] = {"mic": mic, "manager": manager}

    def create(_config: Any, _dir: Path, mgr: VoiceManager, **hooks: Any) -> StandbySession:
        parts["session"] = StandbySession(
            mgr, FakeDetector(),
            ActivationController(cooldown_s=0, on_change=hooks["on_change"]),
            StandbySettings(return_to_standby=False),
            reply=hooks["reply"], on_problem=hooks["on_problem"], guard=hooks["guard"],
        )  # fmt: skip
        return parts["session"]

    monkeypatch.setattr(app_module, "create_voice_manager", lambda *_: manager)
    monkeypatch.setattr(app_module, "create_standby", create)
    return parts


def test_the_face_in_a_spoken_conversation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: list[Any]
) -> None:
    _write(tmp_path, avatar={"enabled": True})
    text = json.loads((tmp_path / "config" / "local_config.json").read_text(encoding="utf-8"))
    text["voice"]["wake"]["enabled"] = True
    (tmp_path / "config" / "local_config.json").write_text(json.dumps(text), encoding="utf-8")
    parts = _standby(monkeypatch)
    _with_model(monkeypatch, FakeModel("I'm here with you."))
    assert _run(tmp_path, "voice", "standby", "--seconds", "20") == 0
    assert seen[:4] == [("idle", True), ("listening", True), ("listening", True),
                        ("thinking", False)]  # fmt: skip
    assert seen[4:6] == [Expression.SAD, ("speaking", False)]
    assert "sound" in seen and "cut off" not in seen
    assert not parts["mic"].is_recording


# The voice manager tells a listener, and never depends on it


class Listener:
    def __init__(self, *, broken: bool = False) -> None:
        self.told: list[Any] = []
        self.broken = broken

    def speaking(self, sound: Any) -> None:
        self.told.append(sound.duration_s)
        if self.broken:
            raise RuntimeError("PRIVATE_DETAIL")

    def silent(self, *, complete: bool) -> None:
        self.told.append(complete)


def _voice(listener: Listener) -> VoiceManager:
    manager = VoiceManager(
        stt=FakeEngine("ears"), tts=FakeEngine("mouth"), microphone=ScriptedMicrophone([]),
        speaker=FakeSpeaker(), available_ram_mb=lambda: 4_000.0,
    )  # fmt: skip
    manager.speech_listener = listener
    return manager


@pytest.mark.parametrize("broken", [False, True])
def test_the_listener_hears_every_piece_and_the_end(
    broken: bool, caplog: pytest.LogCaptureFixture
) -> None:
    listener = Listener(broken=broken)
    assert _voice(listener).speak("Hello")
    assert listener.told == [clip(0.01).duration_s] * 2 + [True]
    assert "PRIVATE_DETAIL" not in caplog.text


def test_the_listener_is_told_about_a_stop_but_not_about_silence() -> None:
    listener = Listener()
    assert not _voice(listener).speak("Hello", should_stop=lambda: bool(listener.told))
    assert listener.told[-1] is False
    listener.told.clear()
    assert not _voice(listener).speak("Hello", should_stop=lambda: True)
    assert listener.told == [], "nothing was heard"


# Privacy


def test_the_avatar_opens_no_connection_program_or_microphone(
    app: SamApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("not allowed")

    # The shared lock restricts its file with a Windows tool, as every other lock of SAM does.
    monkeypatch.setattr("sam.memory.manager.restrict_envelope_permissions", lambda _path: None)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    assert app.open_avatar() is None
    window = app.avatar._window
    app.avatar.show_state(AvatarState.SPEAKING)
    app.avatar.speaking(clip(0.2))
    deadline = time.monotonic() + 5
    while window.pictures < 5 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert window.pictures >= 5 and window.error is None


def test_the_code_uses_no_function_that_could_watch_the_user() -> None:
    folder = Path(app_module.__file__).parents[1] / "avatar"
    code = "".join(path.read_text(encoding="utf-8") for path in folder.glob("*.py"))
    for name in ("BitBlt", "GetDC", "PrintWindow", "SetWindowsHook", "GetAsyncKeyState",
                 "GetForegroundWindow", "GetWindowText", "Clipboard", "eval(", "exec(",
                 "import_module", "urllib", "socket"):  # fmt: skip
        assert name not in code, name
