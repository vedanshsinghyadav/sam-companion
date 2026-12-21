"""Tests for read-only Personality Constitution loading and fail-closed integrity checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sam.core.errors import PersonalityIntegrityError
from sam.personality.loader import (
    EXPECTED_CONSTITUTION_SHA256,
    PersonalityLoader,
    compute_sha256,
)


def test_constitution_loads_verified_rev_2_and_all_7_modes() -> None:
    constitution = PersonalityLoader().load()
    assert constitution.revision == "2.0"
    assert constitution.sha256 == EXPECTED_CONSTITUTION_SHA256
    assert constitution.ai_transparency["is_ai"] is True
    assert set(constitution.modes.keys()) == {
        "companion",
        "best_friend",
        "assistant",
        "teacher",
        "researcher",
        "agent",
        "support",
    }
    # Immutable mapping check
    with pytest.raises(TypeError):
        constitution.modes["companion"] = "replaced"  # type: ignore[index]


def test_missing_constitution_fails_closed(tmp_path: Path) -> None:
    loader = PersonalityLoader(manifest_path=tmp_path / "missing.json")
    with pytest.raises(PersonalityIntegrityError, match="missing"):
        loader.load()


def test_tampered_constitution_fails_sha256_check(copied_constitution: Path) -> None:
    original = copied_constitution.read_text(encoding="utf-8")
    copied_constitution.write_text(original.replace("Warm", "Cold", 1), encoding="utf-8")
    loader = PersonalityLoader(manifest_path=copied_constitution)
    with pytest.raises(PersonalityIntegrityError, match="SHA-256 mismatch"):
        loader.load()


def test_malformed_constitution_even_with_matching_hash_fails(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    digest = compute_sha256(bad)
    with pytest.raises(PersonalityIntegrityError, match="malformed"):
        PersonalityLoader(manifest_path=bad, expected_sha256=digest).load()


def test_constitution_missing_is_ai_disclosure_fails(copied_constitution: Path) -> None:
    data = json.loads(copied_constitution.read_text(encoding="utf-8"))
    data["ai_transparency"]["is_ai"] = False
    copied_constitution.write_text(json.dumps(data), encoding="utf-8")
    digest = compute_sha256(copied_constitution)
    with pytest.raises(PersonalityIntegrityError, match="is_ai"):
        PersonalityLoader(manifest_path=copied_constitution, expected_sha256=digest).load()


def test_invalid_personality_mode_rejected() -> None:
    constitution = PersonalityLoader().load()
    expected_modes = (
        "companion",
        "best_friend",
        "assistant",
        "teacher",
        "researcher",
        "agent",
        "support",
    )
    for mode in expected_modes:
        desc = constitution.get_mode_description(mode)
        assert isinstance(desc, str) and len(desc) > 5
    with pytest.raises(ValueError, match="Unknown personality_mode"):
        constitution.get_mode_description("nonexistent_mode")
