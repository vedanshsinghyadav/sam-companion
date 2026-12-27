"""V11.2 and V11.3: lighter loading, model states, and a running SAM that follows settings."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil
import pytest

import sam.core.app as app_module
from conversation_fakes import FakeModel
from sam.conversation.interfaces import Cancellation, GenerationLimits, Message
from sam.conversation.managed_server import ManagedServerModel
from sam.conversation.setup import keep_loaded_s
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG
from sam.monitoring.models import LISTENING, SPEAKING, ModelError, ModelManager
from sam.voice.audio import quieter
from sam.voice.interfaces import AudioClip
from sam.voice.manager import VoiceManager
from voice_fakes import FakeEngine, FakeSpeaker, ScriptedMicrophone

FAKE = [sys.executable, str(Path(__file__).with_name("fake_llama_server.py"))]


@pytest.fixture()
def app(temp_workspace: Path) -> Any:
    sam = SamApp(root=temp_workspace)
    sam.start()
    yield sam
    sam.shutdown()


@pytest.fixture()
def models(app: SamApp, tmp_path: Path) -> Any:
    """Two chat models that run as small stand-in programs, and two pretended speech models."""
    folder = tmp_path / "models"
    folder.mkdir()
    chat = []
    for name in ("one", "two"):
        (folder / f"{name}.gguf").write_bytes(b"x")
        chat.append(ManagedServerModel(name, folder, command=FAKE))
    assert app.conversation is not None
    app.conversation.models = list(chat)
    app._voice_manager = VoiceManager(
        stt=FakeEngine("ears"), tts=FakeEngine("mouth"), microphone=ScriptedMicrophone([]),
        speaker=FakeSpeaker(), available_ram_mb=lambda: 9_000,
    )  # fmt: skip
    yield chat
    for model in chat:
        model.unload()


def _state(manager: ModelManager, model_id: str) -> Any:
    return next(s for s in manager.states() if s.model_id == model_id)


# Start-up


def _run(code: str, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, *args], capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.strip()


def test_the_version_needs_nothing_else_of_sam() -> None:
    code = (
        "import sys\nfrom sam.cli.main import main\nmain(['version'])\n"
        "print([m for m in sys.modules if m.startswith('sam.') and 'cli' not in m])"
    )
    assert _run(code).endswith("[]")


def test_starting_sam_loads_no_engine_and_no_network_code(temp_workspace: Path) -> None:
    code = (
        "import sys\nfrom sam.core.app import SamApp\napp = SamApp(root=sys.argv[1]); app.start()\n"
        "heavy = ('numpy','onnxruntime','faster_whisper','ctranslate2','sounddevice',"
        "'http.client','tkinter')\n"
        "print([m for m in heavy if m in sys.modules])\napp.shutdown()"
    )
    assert _run(code, str(temp_workspace)) == "[]"


def test_numpy_reserves_little_memory_and_leaves_no_trace() -> None:
    pytest.importorskip("numpy")
    code = (
        "import os, psutil\nfrom sam.voice.numeric import load_numpy\nload_numpy()\n"
        "import numpy\n"
        "print(psutil.Process().memory_info().private // 2**20, "
        "'OPENBLAS_NUM_THREADS' in os.environ, psutil.Process().num_threads())"
    )
    reserved, inherited, threads = _run(code).split()
    assert inherited == "False"
    if sys.platform == "win32":
        assert int(reserved) < 150 and int(threads) < 12


def test_the_users_own_setting_for_numpy_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "3")
    code = (
        "import os\nfrom sam.voice.numeric import load_numpy\nload_numpy()\n"
        "print(os.environ['OPENBLAS_NUM_THREADS'])"
    )
    assert _run(code) == "3"


def test_the_graphics_card_is_asked_once_for_several_checks(
    app: SamApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []
    assert app.resource_monitor is not None
    monkeypatch.setattr(
        type(app.resource_monitor), "gpu",
        lambda _self: asked.append(1) or {"available": True, "memory_free_mb": 5000},
    )  # fmt: skip
    assert [app._free_gpu_mb() for _ in range(5)] == [5000.0] * 5 and len(asked) == 1
    app.forget_gpu_answer()
    app._free_gpu_mb()
    assert len(asked) == 2


# Volume


def test_volume_changes_only_the_sound_that_is_played() -> None:
    pytest.importorskip("numpy")
    loud = AudioClip((1000).to_bytes(2, "little", signed=True) * 100, 16_000)
    half = quieter(loud, 0.5)
    assert half.pcm[:2] == (500).to_bytes(2, "little", signed=True)
    assert half.duration_s == loud.duration_s and quieter(loud, 1.0) is loud
    assert not any(quieter(loud, 0.0).pcm)


# Models


def test_states_describe_every_model_without_loading(app: SamApp, models: Any) -> None:
    states = ModelManager(app).states()
    assert [s.model_id for s in states] == ["chat:one", "chat:two", LISTENING, SPEAKING]
    assert not any(s.loaded for s in states)


def test_only_one_chat_model_is_loaded_at_a_time(app: SamApp, models: Any) -> None:
    manager = ModelManager(app)
    manager.load("chat:one")
    first = models[0].process_id
    assert first and _state(manager, "chat:one").loaded
    manager.load("chat:two")
    assert not models[0].is_loaded and models[1].is_loaded
    assert not psutil.pid_exists(first)
    manager.unload("chat:two")
    assert not any(s.loaded for s in manager.states())


def test_a_model_that_answers_is_never_freed(app: SamApp, models: Any) -> None:
    manager = ModelManager(app, free_mb=lambda: 1.0)
    answer = models[0].stream(
        [Message("user", "hi")], GenerationLimits(20, 0.0, 2048, 20.0), Cancellation()
    )
    next(answer)
    with pytest.raises(ModelError, match="answering"):
        manager.unload("chat:one")
    with pytest.raises(ModelError, match="answering"):
        manager.load("chat:two")
    assert manager.relieve() == [] and models[0].is_loaded
    answer.close()
    assert manager.relieve() == ["one"]


def test_little_memory_frees_only_what_is_unused(app: SamApp, models: Any) -> None:
    free = [5000.0]
    manager = ModelManager(app, free_mb=lambda: free[0])
    manager.load(LISTENING)
    manager.load("chat:one")
    assert manager.relieve() == []
    free[0] = 100.0
    assert set(manager.relieve()) == {"ears", "one"}
    assert manager.relieve() == []


def test_speech_models_are_not_freed_while_voice_works(app: SamApp, models: Any) -> None:
    manager = ModelManager(app, free_mb=lambda: 1.0)
    manager.load(SPEAKING)
    voice = app.voice_manager
    assert voice is not None
    with voice._operation("speaking"):
        with pytest.raises(ModelError, match="listening or speaking"):
            manager.unload(SPEAKING)
        assert manager.relieve() == []
    manager.unload(SPEAKING)
    assert not voice.tts.is_loaded


def test_a_model_that_cannot_load_says_why(app: SamApp, tmp_path: Path) -> None:
    manager = ModelManager(app)
    assert app.conversation is not None
    big = ManagedServerModel("big", tmp_path, command=FAKE, free_ram_mb=lambda: 10.0)
    (tmp_path / "big.gguf").write_bytes(b"x")
    app.conversation.models = [big, ManagedServerModel("gone", tmp_path, command=FAKE)]
    with pytest.raises(ModelError, match="Not enough free main memory"):
        manager.load("chat:big")
    with pytest.raises(ModelError, match="not installed"):
        manager.load("chat:gone")
    with pytest.raises(ModelError, match="no model"):
        manager.load("chat:never")
    assert "Not installed" in (_state(manager, "chat:gone").problem or "")
    assert manager.states(full=True)[0].problem


def test_the_users_own_server_is_shown_but_not_controlled(app: SamApp) -> None:
    manager = ModelManager(app)
    assert app.conversation is not None
    app.conversation.models = [FakeModel(name="theirs")]
    state = manager.states()[0]
    assert (state.can_load, state.place) == (False, "your own server")
    for action in (manager.load, manager.unload):
        with pytest.raises(ModelError, match="your own server"):
            action("chat:theirs")


def test_usage_counts_only_sam_and_her_programs(app: SamApp, models: Any) -> None:
    manager = ModelManager(app)
    alone = manager.usage()
    manager.load("chat:one")
    both = manager.usage()
    assert both.programs > alone.programs and both.memory_mb > alone.memory_mb > 5
    assert 0 <= both.cpu_percent <= 100 and both.free_mb < both.total_mb


# Low-resource mode


def test_low_resource_mode_keeps_less(temp_workspace: Path) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    assert keep_loaded_s(config) == 300
    config["modes"]["resource_mode"] = "low_resource"
    assert keep_loaded_s(config) == 60
    config["conversation"]["keep_loaded_minutes"] = 0
    assert keep_loaded_s(config) == 0
    (temp_workspace / "config" / "local_config.json").write_text(json.dumps(config), "utf-8")
    sam = SamApp(root=temp_workspace)
    sam.start()
    assert sam.voice_manager is not None and sam.voice_manager.saves_memory
    sam.voice_manager.keep_both_loaded = True
    assert not sam.voice_manager._room_for_both(sam.voice_manager.tts)
    sam.shutdown()


# Following settings while running


def _with(app: SamApp, path: str, value: Any) -> dict[str, Any]:
    config = copy.deepcopy(app.config)
    *above, last = path.split(".")
    place = config
    for key in above:
        place = place[key]
    place[last] = value
    return config


def test_a_new_style_keeps_the_loaded_model(app: SamApp, models: Any) -> None:
    ModelManager(app).load("chat:one")
    engine, process = app.conversation, models[0].process_id
    assert app.follow_config(_with(app, "personality.warmth", "warm")) == []
    assert app.follow_config(_with(app, "modes.personality_mode", "teacher")) == []
    assert app.conversation is engine and models[0].process_id == process
    assert engine is not None and engine.settings.style["warmth"] == "warm"
    assert engine.mode_of(engine.new_session()).name == "teacher"


def test_other_model_settings_replace_and_free_the_model(app: SamApp, models: Any) -> None:
    ModelManager(app).load("chat:one")
    engine = app.conversation
    app.follow_config(_with(app, "conversation.context_tokens", 8192))
    assert app.conversation is not engine and not models[0].is_loaded
    assert app.conversation is not None and app.conversation.settings.context_tokens == 8192


def test_a_new_voice_replaces_only_the_voice(app: SamApp) -> None:
    voice, engine = app.voice_manager, app.conversation
    app.follow_config(_with(app, "voice.tts.voice", "hf_beta"))
    assert app.voice_manager is not voice and app.conversation is engine
    assert app.voice_manager is not None and app.voice_manager.tts.model_name == "kokoro/hf_beta"


def test_incognito_closes_memory_at_once(app: SamApp) -> None:
    assert app.conversation is not None
    assert app.conversation.memory.available() == "not_set_up"
    app.follow_config(_with(app, "memory.incognito", True))
    assert app.memory_manager is not None and app.memory_manager.incognito
    assert app.conversation.memory.available() == "incognito"
    app.follow_config(_with(app, "conversation.use_memory", False))
    assert app.conversation.memory.available() == "off"


@pytest.mark.parametrize("module", ["conversation", "voice", "avatar", "memory", "pc_control"])
def test_a_module_can_be_switched_off_and_on_again(app: SamApp, module: str) -> None:
    app.follow_config(_with(app, f"modules.{module}", {"enabled": False}))
    assert not app.registry.get(module).enabled
    app.follow_config(_with(app, f"modules.{module}", {"enabled": True}))
    record = app.registry.get(module)
    assert record.enabled and record.initialized  # Or it would not be closed at the end.
    assert app.conversation is not None and not app.conversation._stopped
    assert app.health()["ok"]


def test_the_avatar_follows_and_stays_where_it_was_moved(
    app: SamApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = app_module.Avatar
    monkeypatch.setattr(
        app_module, "Avatar", lambda *a, **k: create(*a, **k, hidden=True)
    )
    assert app.follow_config(_with(app, "avatar.enabled", True)) == []
    assert app.avatar is not None and app.avatar.is_open
    first = app.avatar
    app.follow_config(_with(app, "avatar.size", 200))
    assert app.avatar is not first and not first.is_open and app.avatar.is_open
    assert app.avatar.placement.height == 200
    app.avatar.close()
    app.avatar.placement = type(app.avatar.placement)(200, (30, 40), True, False)
    app.follow_config(_with(app, "avatar.intensity", "subtle"))
    assert app.avatar.placement.position == (30, 40)
    app.follow_config(_with(app, "avatar.enabled", False))
    assert not app.avatar.is_open
