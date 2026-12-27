"""Tests for `sam voice wake`, `sam voice standby`, their config, and the app wiring."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

import sam.core.app as app_module
from sam.cli import voice_cli
from sam.cli.main import main
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, validate_config
from sam.core.errors import ConfigError
from sam.voice.activation import ActivationController
from sam.voice.errors import AudioDeviceError, VoiceBusyError, VoiceError, VoiceInputError
from sam.voice.manager import VoiceManager
from sam.voice.phrases import LEXICON, MODEL_ID
from sam.voice.standby import StandbySession, StandbySettings
from voice_fakes import (
    QUIET,
    SPEECH,
    SPOKEN,
    WAKE,
    FakeDetector,
    FakeEngine,
    FakeSoundDevice,
    FakeSpeaker,
    ScriptedMicrophone,
)

COMMAND = [QUIET, WAKE, *[QUIET] * 5, *[SPEECH] * 10]


@pytest.fixture()
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


@pytest.fixture()
def rig(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fakes behind the real CLI, app, manager, and session. Stops after one command."""
    mic = ScriptedMicrophone([*COMMAND])
    manager = VoiceManager(
        stt=FakeEngine("ears"),
        tts=FakeEngine("mouth"),
        microphone=mic,
        speaker=FakeSpeaker(),
        available_ram_mb=lambda: 4_000.0,
    )
    parts: dict[str, Any] = {"mic": mic, "manager": manager, "sessions": []}

    def standby(config: Any, _dir: Path, mgr: VoiceManager, **hooks: Any) -> StandbySession:
        session = StandbySession(
            mgr,
            FakeDetector(),
            ActivationController(cooldown_s=0, on_change=hooks["on_change"]),
            StandbySettings(
                return_to_standby=False, speak=config["wake"].get("speak_reply", True)
            ),
            reply=hooks["reply"],
            on_problem=hooks["on_problem"],
            guard=hooks["guard"],
        )
        parts["sessions"].append(session)
        return session

    monkeypatch.setattr(app_module, "create_voice_manager", lambda *_: manager)
    monkeypatch.setattr(app_module, "create_standby", standby)
    return parts


def _run(root: Path, *args: str) -> int:
    return main(["--root", str(root), "--json", "voice", *args])


def _saved(root: Path) -> dict[str, Any]:
    path = root / "config" / "local_config.json"
    return json.loads(path.read_text(encoding="utf-8"))["voice"]["wake"]


# Settings commands


def test_wake_word_is_off_until_turned_on(
    rig: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, "standby", "--seconds", "5") == 1
    assert "sam voice wake on" in capsys.readouterr().out
    assert rig["mic"].opened == 0
    assert DEFAULT_CONFIG["voice"]["wake"]["enabled"] is False


def test_settings_commands_never_open_the_microphone(
    sd: FakeSoundDevice, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for args in (
        ("on",),
        ("add", "hey_friend", "--sounds", "hh ey1 f r eh1 n d"),
        ("enable", "hey_friend"),
        ("enable", "baby"),
        ("disable", "sam"),
        ("list",),
    ):
        assert _run(tmp_path, "wake", *args) == 0
    phrases = {p["name"]: p for p in json.loads(capsys.readouterr().out.split("\n}\n")[-2] + "}")[
        "phrases"
    ]}
    assert phrases["hey_friend"]["enabled"] is True
    assert phrases["baby"]["note"]
    assert _saved(tmp_path)["phrases"] == {
        "hey_friend": {
            "text": "hey friend",
            "sounds": ["HH EY1 F R EH1 N D"],
            "threshold": 0.1,
            "enabled": True,
            "model": MODEL_ID,
        },
        "baby": {"enabled": True},
        "sam": {"enabled": False},
    }
    assert _run(tmp_path, "wake", "remove", "hey_friend") == 0
    assert _run(tmp_path, "wake", "off") == 0
    assert "hey_friend" not in _saved(tmp_path)["phrases"]
    assert _saved(tmp_path)["enabled"] is False
    assert sd.streams == []


def test_refused_changes_save_nothing(tmp_path: Path) -> None:
    for args in (
        ("add", "hey_friend"),  # No model yet, so its sounds cannot be looked up.
        ("add", "hey_friend", "--sounds", "QQ XX ZZ"),
        ("add", "hey_friend", "--sounds", "HH EY1 F R EH1 N D", "--threshold", "2"),
        ("add", "hey_friend", "--sounds", "HH EY1 F R EH1 N D", "--text", "a\nb"),
        ("add", "sam", "--sounds", "HH EY1 F R EH1 N D"),
        ("remove", "sam"),
        ("enable", "nobody"),
    ):
        assert _run(tmp_path, "wake", *args) == 1, args
    assert not (tmp_path / "config" / "local_config.json").exists()


def test_english_phrases_need_no_sounds(tmp_path: Path) -> None:
    folder = tmp_path / "data" / "models" / "voice" / "wake" / MODEL_ID
    folder.mkdir(parents=True)
    (folder / LEXICON).write_text("HEY HH EY1\nFRIEND F R EH1 N D\n", encoding="utf-8")
    assert _run(tmp_path, "wake", "add", "hey_friend") == 0
    assert _saved(tmp_path)["phrases"]["hey_friend"]["sounds"] == ["HH EY1 F R EH1 N D"]


def test_a_damaged_settings_file_is_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "config" / "local_config.json"
    path.parent.mkdir()
    path.write_text("{broken", encoding="utf-8")
    assert _run(tmp_path, "wake", "on") == 1
    assert path.read_text(encoding="utf-8") == "{broken"


def test_a_failed_write_keeps_the_old_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(tmp_path, "wake", "on") == 0
    before = (tmp_path / "config" / "local_config.json").read_bytes()

    def fail(*_args: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("sam.core.config.atomic_write_json", fail)
    app = SamApp(root=tmp_path)
    app.start()
    with pytest.raises(ConfigError):
        app.save_wake_config({"enabled": False})
    assert app.config["voice"]["wake"]["enabled"] is True
    app.shutdown()
    assert (tmp_path / "config" / "local_config.json").read_bytes() == before


@pytest.mark.parametrize(
    "wake",
    [
        [],
        {"enabled": "yes"},
        {"cooldown_seconds": -1},
        {"end_silence_seconds": 0},
        {"max_command_seconds": float("nan")},
        {"max_command_seconds": True},
        {"phrases": []},
        {"phrases": {"Bad Name": {}}},
        {"phrases": {"ok_name\n": {}}},
        {"phrases": {"ok_name": []}},
        {"phrases": {"ok_name": {"path": "C:/x"}}},
        {"phrases": {"ok_name": {"enabled": 1}}},
        {"phrases": {"ok_name": {"threshold": 0}}},
        {"phrases": {"ok_name": {"boost": 99}}},
        {"phrases": {"ok_name": {"sounds": "S AE1 M"}}},
        {"phrases": {"ok_name": {"sounds": []}}},
        {"phrases": {"ok_name": {"sounds": ["S AE1 M\nB EY1 B"]}}},
        {"phrases": {"ok_name": {"text": ""}}},
        {"phrases": {f"p{i}": {} for i in range(51)}},
    ],
)
def test_bad_wake_config_is_rejected(wake: Any) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["voice"]["wake"] = wake
    assert validate_config(config)


def test_settings_from_v4_still_work(tmp_path: Path) -> None:
    old = copy.deepcopy(DEFAULT_CONFIG)
    del old["voice"]["wake"]
    old["voice"]["tts"]["speed"] = 1.3
    path = tmp_path / "config" / "local_config.json"
    path.parent.mkdir()
    path.write_text(json.dumps(old), encoding="utf-8")
    app = SamApp(root=tmp_path)
    app.start()
    assert app.startup_warnings == []
    assert app.config["voice"]["wake"] == DEFAULT_CONFIG["voice"]["wake"]
    app.save_wake_config({"enabled": True})
    app.shutdown()
    assert json.loads(path.read_text(encoding="utf-8"))["voice"]["tts"]["speed"] == 1.3


# Standby command


def _on(root: Path) -> None:
    assert _run(root, "wake", "on") == 0


def test_standby_answers_honestly_without_a_brain(
    rig: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _on(tmp_path)
    capsys.readouterr()
    assert _run(tmp_path, "standby", "--seconds", "20") == 0
    seen = capsys.readouterr()
    assert json.loads(seen.out)["activations"] == 1
    for text in (SPOKEN, "microphone ON", "microphone off", app_module._NO_ANSWER["hi"]):
        assert text in seen.err
    assert len(rig["manager"].speaker.played) == 2
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert written
    assert all(SPOKEN.encode() not in p.read_bytes() for p in written), "nothing said is saved"


def test_an_answer_from_the_conversation_engine_is_used(
    rig: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _on(tmp_path)
    start = SamApp.start

    def start_with_handler(app: SamApp) -> Any:
        app.text_handler = lambda text, source: f"{source}:{len(text)}"
        return start(app)

    monkeypatch.setattr(SamApp, "start", start_with_handler)
    assert _run(tmp_path, "standby", "--seconds", "20") == 0
    assert f"SAM: wake_word:{len(SPOKEN)}" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["Mic off.", "Chup."])
def test_quiet_is_real_and_needs_no_model(
    rig: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    text: str,
) -> None:
    _on(tmp_path)
    rig["manager"].stt.text = text
    asked: list[str] = []
    start = SamApp.start

    def start_with_handler(app: SamApp) -> Any:
        app.text_handler = lambda text, source: asked.append(text) or "I am quiet."
        return start(app)

    monkeypatch.setattr(SamApp, "start", start_with_handler)
    assert _run(tmp_path, "standby", "--seconds", "20") == 0
    seen = capsys.readouterr().err
    assert asked == []
    assert "SAM: " in seen
    off = text == "Mic off."
    said = seen.split("SAM: ")[1].splitlines()[0]
    assert (" M " in said) is off, "says how to turn it on again"
    assert ("■ MUTED" in seen) is off
    assert rig["sessions"][0].muted is off


def test_spoken_answers_can_be_turned_off(rig: dict[str, Any], tmp_path: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["voice"]["wake"] |= {"enabled": True, "speak_reply": False}
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "local_config.json").write_text(json.dumps(config), encoding="utf-8")
    assert _run(tmp_path, "standby", "--seconds", "20") == 0
    assert rig["manager"].speaker.played == []


@pytest.mark.parametrize("args", [(), ("--seconds", "0"), ("--seconds", "nan")])
def test_standby_without_a_terminal_needs_a_time_limit(
    rig: dict[str, Any], tmp_path: Path, args: tuple[str, ...]
) -> None:
    _on(tmp_path)
    assert _run(tmp_path, "standby", *args) == 1
    assert rig["mic"].opened == 0


def test_the_time_limit_closes_the_microphone(rig: dict[str, Any], tmp_path: Path) -> None:
    _on(tmp_path)
    rig["mic"].script = []
    assert _run(tmp_path, "standby", "--seconds", "1") == 0
    assert not rig["mic"].is_recording


def test_a_second_standby_is_refused_until_the_first_ends(
    rig: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two sessions would answer together and could wake each other."""
    _on(tmp_path)
    with SamApp(tmp_path)._only_standby():
        capsys.readouterr()
        assert _run(tmp_path, "standby", "--seconds", "20") == 1
        assert "already running in another window" in capsys.readouterr().out
        assert rig["mic"].opened == 0
    assert _run(tmp_path, "standby", "--seconds", "20") == 0


def test_a_failed_standby_does_not_block_the_next_one(
    rig: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(tmp_path)

    def broken(_detector: Any) -> None:
        raise VoiceError("broken")

    with monkeypatch.context() as patch:
        patch.setattr(rig["manager"], "load_wake_detector", broken)
        assert _run(tmp_path, "standby", "--seconds", "20") == 1
    assert _run(tmp_path, "standby", "--seconds", "20") == 0


def test_a_killed_standby_process_frees_the_lock(tmp_path: Path) -> None:
    code = (
        "import sys, time; from pathlib import Path; from sam.memory.manager import "
        "AdvisoryFileLock; AdvisoryFileLock(Path(sys.argv[1])).acquire(); "
        "print('held', flush=True); time.sleep(60)"
    )
    lock = tmp_path / "data" / "standby.lock"
    app = SamApp(tmp_path)
    other = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", code, str(lock)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert other.stdout is not None
        assert other.stdout.readline().strip() == "held"
        with pytest.raises(VoiceBusyError), app._only_standby():
            pass
    finally:
        other.kill()
        other.communicate()
    with app._only_standby():
        pass


def test_an_unusable_lock_file_is_explained(tmp_path: Path) -> None:
    (tmp_path / "data" / "standby.lock").mkdir(parents=True)
    app = SamApp(tmp_path)
    with pytest.raises(VoiceError, match="lock file"), app._only_standby():
        pass


def test_keys_mute_unmute_and_quit(
    rig: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(tmp_path)
    rig["mic"].script = []
    keys = iter(["", "M", "", "m", "", "c", "q"])
    muted: list[tuple[bool, bool]] = []

    def pressed() -> str:
        if rig["sessions"]:
            muted.append((rig["sessions"][0].muted, rig["mic"].is_recording))
        return next(keys, "")

    monkeypatch.setattr(voice_cli, "_interactive", lambda: True)
    monkeypatch.setattr(voice_cli, "_keys_pressed", pressed)
    assert _run(tmp_path, "standby") == 0
    assert (True, False) in muted
    assert (True, True) not in muted
    assert muted[-1][0] is False


def test_ctrl_c_closes_the_microphone(
    rig: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(tmp_path)
    rig["mic"].script = []
    calls = iter([None, None])

    def pressed() -> str:
        try:
            next(calls)
        except StopIteration:
            raise KeyboardInterrupt from None
        return ""

    monkeypatch.setattr(voice_cli, "_keys_pressed", pressed)
    assert _run(tmp_path, "standby", "--seconds", "20") == 1
    assert not rig["mic"].is_recording
    assert not any(t.name.startswith("sam-voice") for t in threading.enumerate())


def test_a_blocked_microphone_is_reported(
    rig: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _on(tmp_path)
    monkeypatch.setattr("sam.voice.standby._RETRY_DELAYS_S", ())
    rig["mic"].open_errors = [AudioDeviceError("Not allowed.")]
    assert _run(tmp_path, "standby", "--seconds", "20") == 1
    assert "Not allowed." in capsys.readouterr().out


# App wiring


def _session(app: SamApp) -> StandbySession:
    return app.create_standby(
        reply=lambda _t: None, on_change=lambda _s: None, on_problem=lambda _p: None
    )


def test_shutdown_ends_a_running_session(rig: dict[str, Any], tmp_path: Path) -> None:
    _on(tmp_path)
    app = SamApp(root=tmp_path)
    app.start()
    rig["mic"].script = []
    worker = threading.Thread(target=_session(app).run)
    worker.start()
    app.shutdown()
    worker.join(5)
    assert not worker.is_alive()
    assert not rig["mic"].is_recording


def test_a_second_session_ends_the_first(rig: dict[str, Any], tmp_path: Path) -> None:
    _on(tmp_path)
    app = SamApp(root=tmp_path)
    app.start()
    first, second = _session(app), _session(app)
    assert first._stopped
    assert not second._stopped
    app.shutdown()


def test_the_real_session_needs_voice_on_and_16_khz(
    sd: FakeSoundDevice, tmp_path: Path
) -> None:
    _on(tmp_path)
    app = SamApp(root=tmp_path)
    app.start()
    assert _session(app).detector.phrases
    app.config["voice"]["sample_rate"] = 48_000
    with pytest.raises(VoiceInputError):
        _session(app)
    app.set_module_enabled("voice", False)
    with pytest.raises(VoiceError, match="turned off"):
        _session(app)
    app.shutdown()
    assert sd.streams == []


def test_status_reports_the_wake_word(
    sd: FakeSoundDevice, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, "status") == 0
    wake = json.loads(capsys.readouterr().out)["wake_word"]
    assert wake["enabled"] is False
    assert wake["ready"] is False
    assert wake["missing"]
    assert sd.streams == []
