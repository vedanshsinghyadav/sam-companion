"""Tests for `sam voice`, voice config, and the voice module."""

from __future__ import annotations

import copy
import io
import json
import sys
from pathlib import Path

import pytest

import sam.core.app as app_module
from sam.cli import voice_cli
from sam.cli.main import main
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, validate_config
from sam.voice.audio import Microphone
from sam.voice.errors import VoiceBackendError
from sam.voice.manager import VoiceManager
from voice_fakes import SPOKEN, FakeEngine, FakeSoundDevice, FakeSpeaker, clip


@pytest.fixture()
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice()
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    return fake


@pytest.fixture()
def voice(sd: FakeSoundDevice, monkeypatch: pytest.MonkeyPatch) -> VoiceManager:
    """Put fakes behind the real CLI, app, and manager."""
    mgr = VoiceManager(
        stt=FakeEngine("ears"),
        tts=FakeEngine("mouth"),
        microphone=Microphone(max_seconds=1),
        speaker=FakeSpeaker(),
        available_ram_mb=lambda: 4_000.0,
    )
    monkeypatch.setattr(app_module, "create_voice_manager", lambda *_: mgr)
    return mgr


def _speak_into_mic(monkeypatch: pytest.MonkeyPatch, sd: FakeSoundDevice) -> None:
    """Deliver audio the first time SAM polls while recording, then press Enter."""

    def pressed() -> bool:
        sd.streams[-1].deliver(clip(0.5).pcm)
        return True

    monkeypatch.setattr(voice_cli, "_enter_pressed", pressed)


def _terminal(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> list[str]:
    prompts: list[str] = []

    def answer(prompt: str = "") -> str:
        prompts.append(prompt)
        return answers.pop(0)

    monkeypatch.setattr(voice_cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", answer)
    return prompts


def _run(tmp_path: Path, *args: str) -> int:
    return main(["--root", str(tmp_path), "--json", "voice", *args])


def test_starting_sam_opens_no_microphone(
    voice: VoiceManager, sd: FakeSoundDevice, tmp_path: Path
) -> None:
    app = SamApp(root=tmp_path)
    health = app.start()
    assert health["modules"]["voice"]["details"]["microphone_on"] is False
    app.diagnose()
    app.shutdown()
    assert sd.streams == []
    assert voice.stt.loads == voice.tts.loads == 0


def test_missing_models_do_not_make_sam_unhealthy(tmp_path: Path) -> None:
    app = SamApp(root=tmp_path)
    health = app.start()
    app.shutdown()
    assert health["ok"]
    assert health["modules"]["voice"]["details"]["speech_to_text_ready"] is False


@pytest.mark.parametrize(
    ("answers", "review", "text"),
    [
        (["", "a"], "accepted", SPOKEN),
        (["", "what", "e", "", "e", "fixed text"], "edited", "fixed text"),
        (["", "d"], "discarded", ""),
    ],
)
def test_listen_and_review(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answers: list[str],
    review: str,
    text: str,
) -> None:
    _speak_into_mic(monkeypatch, sd)
    prompts = _terminal(monkeypatch, answers)
    assert _run(tmp_path, "listen") == 0
    out, err = capsys.readouterr()
    payload = json.loads(out)
    assert (payload["review"], payload["text"]) == (review, text)
    assert "Press Enter to start" in prompts[0]
    assert err.index("● RECORDING") < err.index("■ Microphone off")
    assert ("cannot answer yet" in err) is (review != "discarded")
    assert sd.open_streams == []
    saved = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert all(SPOKEN.encode() not in p.read_bytes() for p in saved)
    assert not (tmp_path / "data" / "memory").exists()


def test_microphone_opens_only_after_enter(
    voice: VoiceManager, sd: FakeSoundDevice, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cancel(_prompt: str = "") -> str:
        assert sd.streams == []
        raise KeyboardInterrupt

    monkeypatch.setattr(voice_cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", cancel)
    assert _run(tmp_path, "listen") == 1
    assert sd.streams == []


def test_ctrl_c_while_recording_turns_the_microphone_off(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def interrupt() -> bool:
        assert sd.open_streams
        raise KeyboardInterrupt

    _terminal(monkeypatch, [""])
    monkeypatch.setattr(voice_cli, "_enter_pressed", interrupt)
    assert _run(tmp_path, "listen") == 1
    assert sd.open_streams == []
    assert "nothing was kept" in capsys.readouterr().err


def test_listen_without_a_terminal_needs_a_time_limit(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(voice_cli, "_interactive", lambda: False)
    assert _run(tmp_path, "listen") == 1
    assert _run(tmp_path, "listen", "--seconds", "9999") == 1
    assert sd.streams == []
    _speak_into_mic(monkeypatch, sd)
    capsys.readouterr()
    assert _run(tmp_path, "listen", "--seconds", "1", "--language", "en") == 0
    assert json.loads(capsys.readouterr().out)["review"] == "not_reviewed"
    assert voice.stt.languages == ["en"]


def test_nothing_heard(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    voice.stt.text = ""
    _speak_into_mic(monkeypatch, sd)
    _terminal(monkeypatch, [""])
    assert _run(tmp_path, "listen") == 1
    assert json.loads(capsys.readouterr().out)["review"] == "nothing_heard"


def test_missing_model_is_reported_before_recording(
    voice: VoiceManager,
    sd: FakeSoundDevice,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    voice.stt.gaps = ["model.bin"]
    _terminal(monkeypatch, [])
    assert _run(tmp_path, "listen") == 1
    assert "model.bin" in json.loads(capsys.readouterr().out)["error"]
    assert sd.streams == []


def _pipe(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="cp1252"))


def test_say_reads_utf8_and_reports_the_result(
    voice: VoiceManager,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _pipe(monkeypatch, "नमस्ते दोस्त".encode())
    assert _run(tmp_path, "say", "--text-stdin") == 0
    assert json.loads(capsys.readouterr().out)["finished"] is True
    assert voice.speaker.played


def test_say_can_be_stopped_with_enter(
    voice: VoiceManager,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    voice.tts.piece_seconds = 5.0
    _terminal(monkeypatch, ["hello"])
    monkeypatch.setattr(voice_cli, "_enter_pressed", lambda: True)
    assert _run(tmp_path, "say") == 0
    assert json.loads(capsys.readouterr().out)["finished"] is False


def test_say_refuses_text_destroyed_by_powershell(
    voice: VoiceManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pipe(monkeypatch, b"?????? ????")
    assert _run(tmp_path, "say", "--text-stdin") == 1
    assert voice.speaker.played == []


def test_engine_error_exits_cleanly(
    voice: VoiceManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice.tts.error = VoiceBackendError("engine failed")
    _pipe(monkeypatch, b"hello")
    assert _run(tmp_path, "say", "--text-stdin") == 1


def test_devices_and_status(
    voice: VoiceManager, sd: FakeSoundDevice, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, "devices") == 0
    listed = json.loads(capsys.readouterr().out)
    assert [m["name"] for m in listed["microphones"]] == ["Mic Array", "USB Mic"]
    assert _run(tmp_path, "status") == 0
    assert sd.streams == []


def test_disabled_voice_cannot_be_used(
    voice: VoiceManager, sd: FakeSoundDevice, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = ["--root", str(tmp_path), "--json"]
    assert main([*root, "modules", "--disable", "voice"]) == 0
    for command in (["listen", "--seconds", "1"], ["devices"], ["status"]):
        capsys.readouterr()
        assert _run(tmp_path, *command) == 1
        assert "turned off" in json.loads(capsys.readouterr().out)["error"]
    assert sd.streams == []


def test_disabling_voice_at_runtime_frees_it(
    voice: VoiceManager, sd: FakeSoundDevice, tmp_path: Path
) -> None:
    app = SamApp(root=tmp_path)
    assert app.voice_manager is None
    app.start()
    app.voice_manager.start_recording()
    app.set_module_enabled("voice", False)
    assert app.voice_manager is None
    assert sd.open_streams == []
    app.shutdown()


def test_submit_text_uses_the_handler_when_there_is_one(tmp_path: Path) -> None:
    app = SamApp(root=tmp_path)
    assert app.submit_text("hi", source="voice") is None
    app.text_handler = lambda text, source: f"{source}:{text}"
    assert app.submit_text("hi", source="voice") == "voice:hi"


def test_default_config_file_matches_the_code() -> None:
    path = Path(__file__).parent.parent / "config" / "default_config.json"
    assert json.loads(path.read_text(encoding="utf-8")) == DEFAULT_CONFIG
    assert validate_config(DEFAULT_CONFIG) == []


def test_older_config_without_voice_still_works(tmp_path: Path) -> None:
    old = copy.deepcopy(DEFAULT_CONFIG)
    del old["voice"], old["modules"]["voice"]
    assert validate_config(old) == []
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "local_config.json").write_text(json.dumps(old), encoding="utf-8")
    app = SamApp(root=tmp_path)
    assert app.start()["ok"]
    assert app.startup_warnings == []
    assert app.voice_manager.stt.model_name == "faster-whisper-small"
    app.shutdown()


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("input_device", ""),
        ("output_device", 3),
        ("sample_rate", 100),
        ("sample_rate", True),
        ("sample_rate", 16000.5),
        ("max_record_seconds", 0),
        ("max_record_seconds", 9999),
        ("press_enter_to_record", "yes"),
        ("stt", []),
        ("stt.backend", "cloud"),
        ("stt.model", "../../evil"),
        ("stt.model", "C:evil"),
        ("stt.language", ["hi"]),
        ("stt.device", "tpu"),
        ("tts.backend", None),
        ("tts.voice", "a/b"),
        ("tts.speed", 5),
        ("tts.speed", float("nan")),
    ],
)
def test_bad_voice_config_is_refused(path: str, value: object) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    target = config["voice"]
    *parents, key = path.split(".")
    for parent in parents:
        target = target[parent]
    target[key] = value
    assert any(f"voice.{path}" in error for error in validate_config(config))


def test_voice_config_must_be_an_object() -> None:
    assert validate_config({**DEFAULT_CONFIG, "voice": None})
    assert validate_config({**DEFAULT_CONFIG, "voice": {}}) == []
