"""V6.8: the model process that SAM starts and stops herself."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psutil
import pytest

from sam.conversation.errors import ModelUnavailableError
from sam.conversation.interfaces import Cancellation, ChatModel, GenerationLimits, Message
from sam.conversation.managed_server import SERVER_DIR, ManagedServerModel

FAKE = [sys.executable, str(Path(__file__).with_name("fake_llama_server.py"))]
ASK = [Message("user", "hello")]
Make = Callable[..., ManagedServerModel]


@pytest.fixture()
def make(tmp_path: Path) -> Iterator[Make]:
    made: list[ManagedServerModel] = []

    def build(behaviour: str = "ok", **options: Any) -> ManagedServerModel:
        (tmp_path / "m.gguf").write_text(behaviour, encoding="utf-8")
        model = ManagedServerModel("m", tmp_path, command=FAKE, **options)
        made.append(model)
        return model

    yield build
    for model in made:
        model.unload()


def _answer(model: ManagedServerModel, cancelled: Cancellation | None = None) -> str:
    cancelled = Cancellation() if cancelled is None else cancelled
    return "".join(model.stream(ASK, GenerationLimits(), cancelled))


def _gone(pid: int | None) -> bool:
    assert pid is not None
    for _ in range(100):
        if not psutil.pid_exists(pid):
            return True
        time.sleep(0.05)
    return False


def test_it_starts_on_first_use_and_stays_loaded(make: Make) -> None:
    model = make("slow", context_tokens=2048, free_gpu_mb=lambda: 8000.0)
    assert isinstance(model, ChatModel)
    assert model.problem() is None
    assert not model.is_loaded
    assert _answer(model) == "all 2048 off True"
    pid = model.process_id
    assert _answer(model) == "all 2048 off True"
    assert model.process_id == pid
    model.unload()
    assert _gone(pid)
    model.unload()
    assert _answer(model)  # It can start again.


def test_the_key_is_not_on_the_command_line(make: Make) -> None:
    model = make()
    _answer(model)
    process = psutil.Process(model.process_id)
    key = process.environ()["LLAMA_API_KEY"]
    assert len(key) >= 32
    assert key not in " ".join(process.cmdline())
    # A virtual environment's python.exe runs the real one as a child.
    family = [process, *process.children(recursive=True)]
    ports = [c for p in family for c in p.net_connections("tcp") if c.status == "LISTEN"]
    assert [c.laddr.ip for c in ports] == ["127.0.0.1"]
    model.unload()
    assert all(_gone(p.pid) for p in family)


def test_settings_from_outside_do_not_reach_the_process(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLAMA_ARG_HOST", "0.0.0.0")  # noqa: S104
    monkeypatch.setenv("HF_TOKEN", "x")
    model = make()
    _answer(model)
    environment = psutil.Process(model.process_id).environ()
    assert "LLAMA_ARG_HOST" not in environment
    assert "HF_TOKEN" not in environment


def test_it_stops_when_unused(make: Make) -> None:
    model = make(keep_loaded_s=0.2)
    _answer(model)
    pid = model.process_id
    assert _gone(pid)
    assert not model.is_loaded


def test_missing_files_and_low_memory_let_another_model_try(tmp_path: Path, make: Make) -> None:
    missing = ManagedServerModel("none", tmp_path)
    assert SERVER_DIR in str(missing.problem())
    with pytest.raises(ModelUnavailableError, match="not installed"):
        _answer(missing)
    for options, kind in (
        ({"free_gpu_mb": lambda: 100.0}, "graphics"),
        ({"free_ram_mb": lambda: 100.0}, "main"),
    ):
        model = make(**options)
        assert f"Not enough free {kind} memory" in str(model.problem())
        with pytest.raises(ModelUnavailableError, match=kind):
            _answer(model)
        assert not model.is_loaded


def test_without_a_graphics_card_the_processor_is_used(make: Make) -> None:
    assert _answer(make()).startswith("0 ")


def test_a_crash_while_loading_is_reported(make: Make) -> None:
    with pytest.raises(ModelUnavailableError, match="stopped while starting"):
        _answer(make("crash"))


def test_a_crash_later_is_repaired(make: Make) -> None:
    model = make()
    _answer(model)
    psutil.Process(model.process_id).kill()
    time.sleep(0.2)
    assert _answer(model)


def test_a_model_that_never_gets_ready_is_given_up(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sam.conversation.managed_server._START_LIMIT_S", 0.5)
    model = make("stuck")
    with pytest.raises(ModelUnavailableError, match="too long"):
        _answer(model)
    assert not model.is_loaded


def test_cancelling_while_loading_returns_at_once(make: Make) -> None:
    model = make("stuck")
    cancelled = Cancellation()
    threading.Timer(0.3, cancelled.cancel).start()
    started = time.monotonic()
    assert _answer(model, cancelled) == ""
    assert time.monotonic() - started < 4


def test_prepare_loads_ahead_and_never_raises(make: Make, tmp_path: Path) -> None:
    model = make()
    model.prepare()
    for _ in range(100):
        if model.is_loaded:
            break
        time.sleep(0.05)
    assert model.is_loaded
    ManagedServerModel("none", tmp_path).prepare()


def test_the_process_ends_when_sam_crashes(tmp_path: Path) -> None:
    (tmp_path / "m.gguf").write_text("ok", encoding="utf-8")
    code = (
        "import os,sys\n"
        "from pathlib import Path\n"
        "from sam.conversation.interfaces import *\n"
        "from sam.conversation.managed_server import ManagedServerModel as M\n"
        "m = M('m', Path(sys.argv[1]), command=sys.argv[2:])\n"
        "list(m.stream([Message('user', 'x')], GenerationLimits(), Cancellation()))\n"
        "print(m.process_id, flush=True)\n"
        "os._exit(1)\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, str(tmp_path), *FAKE],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert _gone(int(done.stdout)), done.stderr


def test_a_relative_folder_works_although_the_process_runs_elsewhere(
    make: Make, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    make()  # Writes the model file.
    monkeypatch.chdir(tmp_path.parent)
    model = ManagedServerModel("m", Path(tmp_path.name), command=FAKE)
    try:
        assert model.model_file.is_absolute()
        assert model.program.is_absolute()
        assert _answer(model)
    finally:
        model.unload()


def test_a_model_that_is_freed_after_each_answer_is_not_loaded_early(make: Make) -> None:
    model = make(keep_loaded_s=0)
    model.prepare()
    assert not model.stays_loaded
    assert not model.is_loaded
    assert _answer(model)


def test_a_model_knows_whether_it_fits_once_another_is_gone(tmp_path: Path) -> None:
    megabyte = 2**20
    for name, size in (("big", 6), ("small", 4)):
        with (tmp_path / f"{name}.gguf").open("wb") as file:
            file.truncate(size * megabyte)

    def model(name: str, ram: float, gpu: float | None = None) -> ManagedServerModel:
        return ManagedServerModel(
            name, tmp_path, free_ram_mb=lambda: ram, free_gpu_mb=lambda: gpu
        )

    small, needed = model("small", 0), model("big", 0).required_mb
    assert model("big", needed - 4).fits_after([small])
    assert not model("big", needed - 5).fits_after([small])
    assert not model("big", needed - 4).fits_after([])
    # What lies in main memory makes no room on the graphics card.
    assert not model("big", 10**6, gpu=needed - 4).fits_after([small])
    small.on_gpu = True
    assert model("big", 0, gpu=needed - 4).fits_after([small])
