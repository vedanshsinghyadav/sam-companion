"""V6.7: telling Hindi, English, and Hinglish apart."""

from __future__ import annotations

import pytest

from sam.core.language import Language, detect_language, has_roman_hindi


@pytest.mark.parametrize(
    ("text", "name", "devanagari"),
    [
        ("Explain this concept in simple English.", "english", False),
        ("SAM, mera laptop slow kyun hai?", "hinglish", False),
        ("Iska ek numerical example do.", "hinglish", False),
        ("Ab next topic samjhao.", "hinglish", False),
        ("kya haal hai", "hinglish", False),
        ("aap kaise hain", "hindi", False),
        ("मेरा लैपटॉप धीमा क्यों है?", "hindi", True),
        ("मेरा laptop slow क्यों है?", "hinglish", True),
        ("Turn on the band in my room", "english", False),
        ("Call Abhi please", "english", False),
        ("Abhi call karo", "hinglish", False),
        ("What does नमस्ते mean in English?", "english", False),
        ("What is the meaning of namaste?", "english", False),
        ("What is mausam ka haal?", "hinglish", False),
    ],
)
def test_detection(text: str, name: str, devanagari: bool) -> None:
    assert detect_language(text) == Language(name, devanagari)


@pytest.mark.parametrize("text", ["ok", "Python", "123", "", "!?"])
def test_neutral_text_has_no_language(text: str) -> None:
    assert detect_language(text) is None


@pytest.mark.parametrize(
    "text",
    ["Gaana chalao", "Darwaza kholo", "Tumne khana khaya", "Mausam dikhao", "Alarm lagao"],
)
def test_short_hindi_commands_are_recognized(text: str) -> None:
    assert has_roman_hindi(text)


def test_voice_code() -> None:
    assert [Language(n).code for n in ("english", "hindi", "hinglish")] == ["en", "hi", "hi"]
