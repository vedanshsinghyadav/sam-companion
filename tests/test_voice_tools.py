"""Tests for the opt-in model setup script and the benchmark's word scoring."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request
from pathlib import Path

import pytest

TOOLS = Path(__file__).parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import get_voice_models  # noqa: E402
from voice_benchmark import word_errors  # noqa: E402

DATA = b"model bytes"


@pytest.fixture()
def item(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(DATA))
    return {
        "set": "demo",
        "file": "a/model.bin",
        "bytes": str(len(DATA)),
        "sha256": hashlib.sha256(DATA).hexdigest(),
        "url": "https://example.invalid/model.bin",
    }


def test_verified_file_is_kept(item: dict[str, str], tmp_path: Path) -> None:
    get_voice_models.fetch(item, tmp_path / "a" / "model.bin")
    assert (tmp_path / "a" / "model.bin").read_bytes() == DATA


@pytest.mark.parametrize(
    "change", [{"sha256": "0"}, {"bytes": "3"}, {"url": "http://example.invalid/x"}]
)
def test_wrong_file_leaves_nothing(
    item: dict[str, str], tmp_path: Path, change: dict[str, str]
) -> None:
    with pytest.raises(SystemExit):
        get_voice_models.fetch(item | change, tmp_path / "model.bin")
    assert list(tmp_path.iterdir()) == []


def test_nothing_is_downloaded_without_a_yes(
    item: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([item]), encoding="utf-8")
    monkeypatch.setattr(get_voice_models, "MANIFEST", manifest)
    monkeypatch.setattr(sys, "argv", ["x", "demo", "--dest", str(tmp_path / "out")])
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    assert get_voice_models.main() == 1
    assert not (tmp_path / "out").exists()


def test_manifest_is_pinned() -> None:
    for entry in json.loads((TOOLS / "voice_models.json").read_text(encoding="utf-8")):
        assert entry["url"].startswith("https://")
        assert "/main/" not in entry["url"]
        assert len(entry["sha256"]) == 64
        assert ".." not in entry["file"]


def test_word_scoring() -> None:
    assert word_errors("मुझे ज़रूरी काम है।", "मुझे जरूरी काम है") == (0, 4)
    assert word_errors("open my project", "open the project now") == (2, 3)
