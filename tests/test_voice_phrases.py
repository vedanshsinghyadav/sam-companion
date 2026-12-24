"""Wake phrase and alias tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from sam.voice.errors import VoiceInputError
from sam.voice.phrases import (
    BUILTIN_PHRASES,
    LEXICON,
    MAX_SAVED,
    MODEL_ID,
    add_phrase,
    look_up_sounds,
    phrase_problem,
    phrases_from_config,
    remove_phrase,
    set_phrase_enabled,
    usable_phrases,
)

FRIEND = "HH EY1 F R EH1 N D"


def test_requested_phrases_are_built_in_and_valid() -> None:
    assert list(BUILTIN_PHRASES) == [
        "sam",
        "samriddhi",
        "hey_samriddhi",
        "baby",
        "baccha",
        "sunna",
        "sunooo",
    ]
    usable, problems = usable_phrases(replace(p, enabled=True) for p in BUILTIN_PHRASES.values())
    assert len(usable) == 7
    assert problems == {}


def test_only_the_tested_names_start_enabled() -> None:
    assert [p.phrase_id for p in phrases_from_config({}) if p.enabled] == ["sam", "hey_samriddhi"]
    assert all(
        BUILTIN_PHRASES[p].note for p in ("samriddhi", "baby", "baccha", "sunna", "sunooo")
    )


@pytest.mark.parametrize(
    ("name", "sounds"),
    [
        ("Bad Name", [FRIEND]),
        ("x", [FRIEND]),
        ("a\n", [FRIEND]),
        ("ok\n", [FRIEND]),
        ("ok_name", []),
        ("ok_name", ["S QQ M"]),
        ("ok_name", ["S AE1"]),
        ("ok_name", ["S T R"]),
        ("ok_name", ["s ae1 m"]),
        ("ok_name", ["S AE1 M @other"]),
        ("ok_name", ["S AE1 M\nB EY1 B IY0"]),
        ("ok_name", ["S AE1 M :9 #0"]),
        ("ok_name", ["AE1 " * 31]),
    ],
)
def test_unusable_phrases_are_explained_and_refused(name: str, sounds: list[str]) -> None:
    """An unknown sound would end the whole program inside the engine."""
    assert phrase_problem(name, sounds)
    with pytest.raises(VoiceInputError):
        add_phrase({}, name, "text", sounds)


def test_add_enable_disable_remove() -> None:
    saved = add_phrase({}, "hey_friend", "Hey friend", [FRIEND])
    assert saved["hey_friend"]["enabled"] is False
    assert saved["hey_friend"]["model"] == MODEL_ID
    on = set_phrase_enabled(saved, "hey_friend", True)
    assert on["hey_friend"]["enabled"] is True
    assert saved["hey_friend"]["enabled"] is False, "the input must not change"
    assert "hey_friend" in {p.phrase_id for p in usable_phrases(phrases_from_config(on))[0]}
    assert remove_phrase(set_phrase_enabled(on, "hey_friend", False), "hey_friend") == {}


def test_duplicates_are_refused() -> None:
    saved = add_phrase({}, "hey_friend", "Hey friend", [FRIEND])
    for name, sounds in (("hey_friend", ["B AY1 B AY1"]), ("sam", [FRIEND]), ("other", [FRIEND])):
        with pytest.raises(VoiceInputError):
            add_phrase(saved, name, "x", sounds)
    with pytest.raises(VoiceInputError, match="same as 'sam'"):
        add_phrase({}, "samuel", "x", ["S AE1 M"])


def test_unknown_and_built_in_phrases_cannot_be_removed() -> None:
    for name in ("nobody", "sam"):
        with pytest.raises(VoiceInputError):
            remove_phrase({}, name)
    with pytest.raises(VoiceInputError):
        set_phrase_enabled({}, "nobody", True)


def test_number_of_saved_phrases_is_limited() -> None:
    saved = {f"p{i}_x": {} for i in range(MAX_SAVED)}
    with pytest.raises(VoiceInputError):
        add_phrase(saved, "hey_friend", "x", [FRIEND])


def test_a_phrase_for_another_model_is_never_used() -> None:
    saved = add_phrase({}, "hey_friend", "Hey friend", [FRIEND])
    saved["hey_friend"] |= {"model": "older-model", "enabled": True}
    usable, problems = usable_phrases(phrases_from_config(saved))
    assert "hey_friend" not in {p.phrase_id for p in usable}
    assert "older-model" in problems["hey_friend"]
    with pytest.raises(VoiceInputError, match="older-model"):
        set_phrase_enabled(saved, "hey_friend", True)


def test_a_hand_edited_phrase_without_sounds_is_reported_not_used() -> None:
    _, problems = usable_phrases(phrases_from_config({"mystery": {"enabled": True}}))
    assert "mystery" in problems


def test_an_update_keeps_choices_and_brings_new_sounds(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = set_phrase_enabled({}, "baby", True)
    assert saved == {"baby": {"enabled": True}}
    better = replace(BUILTIN_PHRASES["baby"], sounds=("B EY1 B IY1",))
    monkeypatch.setitem(BUILTIN_PHRASES, "baby", better)
    phrase = {p.phrase_id: p for p in phrases_from_config(saved)}["baby"]
    assert phrase.enabled
    assert phrase.sounds == ("B EY1 B IY1",)


def test_english_words_are_looked_up(tmp_path: Path) -> None:
    folder = tmp_path / MODEL_ID
    folder.mkdir()
    (folder / LEXICON).write_text(
        "HEY HH EY1\nFRIEND F R EH1 N D\nFRIEND X\nODD Q Q1\n", encoding="utf-8"
    )
    assert look_up_sounds("Hey friend", tmp_path) == FRIEND
    assert look_up_sounds("hey दोस्त", tmp_path) is None
    assert look_up_sounds("odd", tmp_path) is None
    assert look_up_sounds("", tmp_path) is None
