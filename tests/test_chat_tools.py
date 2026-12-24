"""Tests for the opt-in download of the AI model and its runner."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

TOOLS = Path(__file__).parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import get_chat_model  # noqa: E402

from sam.conversation.managed_server import ManagedServerModel  # noqa: E402
from sam.core.config import DEFAULT_CONFIG  # noqa: E402


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        for name, data in files.items():
            packed.writestr(name, data)
    return out.getvalue()


def _entry(name: str, data: bytes, **extra: Any) -> dict[str, Any]:
    return {
        "set": "demo",
        "file": name,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "url": f"https://example.invalid/{name}",
        **extra,
    }


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: dict[str, bytes], answer: str = "yes"
) -> int:
    entries = [
        _entry(name, data, **({"unpack_to": "llama-server"} if name.endswith("zip") else {}))
        for name, data in served.items()
    ]
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps(entries), encoding="utf-8")
    monkeypatch.setattr(get_chat_model, "MANIFEST", manifest)
    monkeypatch.setattr(sys, "argv", ["x", "demo", "--dest", str(tmp_path / "out")])
    monkeypatch.setattr("builtins.input", lambda _prompt: answer)
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda url, **_k: io.BytesIO(served[url.rsplit("/", 1)[1]])
    )
    return get_chat_model.main()


def test_manifest_is_pinned_and_fits_sams_settings() -> None:
    entries = json.loads((TOOLS / "chat_models.json").read_text(encoding="utf-8"))
    for entry in entries:
        assert entry["url"].startswith("https://")
        assert "/main/" not in entry["url"]
        assert "/latest/" not in entry["url"]
        assert len(entry["sha256"]) == 64
        assert "/" not in entry["file"]
    files = {entry["file"] for entry in entries}
    assert {f"{name}.gguf" for name in DEFAULT_CONFIG["conversation"]["models"]} <= files


def test_nothing_is_downloaded_without_a_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(tmp_path, monkeypatch, {"a.gguf": b"x"}, answer="") == 1
    assert not (tmp_path / "out").exists()


def test_installed_files_are_where_sam_looks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    served = {"r.zip": _zip({program: b"p"}), "dll.zip": _zip({"b.dll": b"d"}), "a.gguf": b"x"}
    assert _run(tmp_path, monkeypatch, served) == 0
    out = tmp_path / "out"
    assert ManagedServerModel("a", out).missing() == []
    assert not list(out.glob("*.zip"))
    # A second run finds everything and asks nothing.
    assert _run(tmp_path, monkeypatch, served, answer="must not be asked") == 0


@pytest.mark.parametrize("name", ["../evil.exe", "/evil.exe", "C:/evil.exe", "a/../../evil.exe"])
def test_an_archive_cannot_write_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    with pytest.raises(SystemExit):
        _run(tmp_path, monkeypatch, {"r.zip": _zip({"good.dll": b"g", name: b"e"})})
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["m.json"]


def test_a_changed_model_is_downloaded_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(tmp_path, monkeypatch, {"a.gguf": b"good"}) == 0
    (tmp_path / "out" / "a.gguf").write_bytes(b"evil")
    assert _run(tmp_path, monkeypatch, {"a.gguf": b"good"}) == 0
    assert (tmp_path / "out" / "a.gguf").read_bytes() == b"good"
