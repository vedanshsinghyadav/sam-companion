"""V9: a language model must not say that it did something on the PC."""

from __future__ import annotations

import pytest

from sam.conversation.claims import about_the_pc, is_false_claim, without_false_claims


@pytest.mark.parametrize(
    "sentence",
    [
        "मैं Opera खोल रही हूँ।", "मैं नोटपैड खोल रही हूँ।",
        "मैं Opera खोल सकती हूँ।", "I can open Opera for you.",
        "Would you like me to open Visual Studio Code now?", "I'm opening Opera.",
        "I will now open it.", "I have opened Notepad for you.", "Notepad is now open.",
        "I have noted that you have allowed Opera.", "I understand you are allowing Opera.",
        "I understand you've allowed the calculator, but I will wait.",
        "Okay, I see you have given permission for Visual Studio Code.", "Opening Opera now.",
        "Main Opera khol rahi hoon.", "Maine Opera khol diya.", "मैंने Opera खोल दिया है।",
        "Opera खुल गया।", "तुमने Opera की इजाज़त दे दी है।", "क्या मैं इसे खोलूँ?",
    ],
)  # fmt: skip
def test_false_claims(sentence: str) -> None:
    assert is_false_claim(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "I cannot open the calculator because you have not allowed it yet.",
        "I am unable to open Notepad for you.", "मैं उसे खुद नहीं खोल सकती।",
        "I don't open apps.", "Main ise nahi khol sakti.", "Yes, the library is open until five.",
        "You can open a bank account online.", "दुकान सुबह खुल गई थी।", "To close it, press Alt F4.",
        "Open source means that the code is public.", "You have given a good example.",
        "What do you want to open?",
        "She opened the door.", "उसने दरवाज़ा खोल दिया।",
    ],
)  # fmt: skip
def test_true_sentences_stay(sentence: str) -> None:
    assert not is_false_claim(sentence)


def test_what_really_happened_may_be_told() -> None:
    assert not is_false_claim("I have opened Notepad for you.", acted=True)
    assert is_false_claim("I'm opening Opera.", acted=True)


def test_only_talk_about_the_pc_is_checked() -> None:
    assert about_the_pc(["hello", "Opera allow."])
    assert about_the_pc(["ओपेरा खोलो"])
    assert not about_the_pc(["hello", "tell me about physics"])


def test_a_claim_split_over_pieces_is_found_and_the_rest_dropped() -> None:
    pieces = iter(["Sure", ". I'm op", "ening Op", "era.gx now", ". What", " next?"])
    assert list(without_false_claims(pieces, "Nothing done.")) == ["Sure. ", "Nothing done."]
    whole = ["It opens at 9", ".30 every", " day. Bye"]
    assert "".join(without_false_claims(whole, "X")) == "".join(whole)
