"""Shared pytest fixtures for SAM V1 tests."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sam.core.config import DEFAULT_CONFIG
from sam.personality.loader import DEFAULT_CONSTITUTION_PATH

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def temp_workspace(tmp_path: Path) -> Path:
    """Create an isolated temporary SAM workspace with default_config.json."""
    ws = tmp_path / "sam_ws"
    (ws / "config").mkdir(parents=True)
    (ws / "config" / "default_config.json").write_text(
        json.dumps(DEFAULT_CONFIG, indent=2),
        encoding="utf-8",
    )
    return ws


@pytest.fixture
def copied_constitution(tmp_path: Path) -> Path:
    """Return an isolated copy of constitution.json for tamper/missing tests."""
    target = tmp_path / "constitution.json"
    shutil.copy2(DEFAULT_CONSTITUTION_PATH, target)
    return target
