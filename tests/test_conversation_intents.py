"""V6.2, V6.4, and V6.7: what messages mean, unfinished speech, and speakable text."""

from __future__ import annotations

import pytest

from sam.conversation.intents import (
    Intent,
    Quiet,
    confirmation,
    is_unfinished,
    understand,
    wants_quiet,
)
from sam.conversation.text import sentences, speakable

TALK, FOLLOW, REMEMBER, RECALL, RESET = (
    Intent.TALK, Intent.FOLLOW_UP, Intent.REMEMBER, Intent.RECALL, Intent.RESET,
)  # fmt: skip


@pytest.mark.parametrize(
    ("text", "intent", "detail"),
    [
        ("Remember that my exam is on Monday", REMEMBER, "my exam is on Monday"),
        ("remember, I am vegetarian", REMEMBER, "I am vegetarian"),
        ("Remember: I like tea", REMEMBER, "I like tea"),
        ("Can you remember that I like tea?", REMEMBER, "I like tea"),
        ("Don't forget that I am vegetarian", REMEMBER, "I am vegetarian"),
        ("SAM, yaad rakhna ki kal chhutti hai", REMEMBER, "kal chhutti hai"),
        ("mujhe chai pasand hai, yaad rakh lo", REMEMBER, "mujhe chai pasand hai"),
        ("याद रखना कि कल छुट्टी है", REMEMBER, "कल छुट्टी है"),
        ("मुझे चाय पसंद है, याद रख लो", REMEMBER, "मुझे चाय पसंद है"),
        ("remember this", REMEMBER, ""),
        ("Yeh yaad rakhna", REMEMBER, ""),
        ("Haan, yaad rakho.", REMEMBER, ""),
        ("What do you remember?", RECALL, ""),
        ("What do you remember about me?", RECALL, ""),
        ("mere baare mein tumhe kya yaad hai", RECALL, ""),
        ("mere baare mein kya yaad hai?", RECALL, ""),
        ("मेरे बारे में तुम्हें क्या याद है?", RECALL, ""),
        ("Let's start over", RESET, ""),
    ],
)
def test_requests_that_need_no_model(text: str, intent: Intent, detail: str) -> None:
    understood = understand(text)
    assert (understood.intent, understood.detail) == (intent, detail)


@pytest.mark.parametrize(
    "text",
    [
        "yaad rakhna mushkil hai",
        "याद रखना मुश्किल है",
        "itna sab kaise yaad rakhna",
        "इतना सब कैसे याद रखना",
        "Mujhe yaad rakhna",
        "remember what I said",
        "remember that day in Goa",
        "Remember when we talked about cats?",
        "Remember to call mom",
        "Can you remember my name?",
        "Do you remember me?",
        "Start the machine again after lunch",
        "yes",
    ],
)
def test_ordinary_talk_is_not_a_request(text: str) -> None:
    understood = understand(text)
    if text == "Mujhe yaad rakhna":  # "Remember me": SAM asks what exactly.
        assert understood.detail == ""
        return
    assert understood.intent in (TALK, FOLLOW), understood


@pytest.mark.parametrize(
    ("text", "needs_context"),
    [
        ("Explain this", True),
        ("Translate this to Hindi", True),
        ("explain it in simple words", True),
        ("Iska ek numerical example do.", True),
        ("इसका मतलब क्या है?", True),
        ("Iska matlab?", True),
        ("Translate this to Hindi: good morning", False),
        ("Summarize this: The cat sat on the mat", False),
        ("Explain this code: print(1)", False),
        ("translate this sentence into Hindi: The weather is nice today", False),
        ("Uski shaadi kal hai", False),
        ("Ab next topic samjhao.", False),
    ],
)
def test_only_empty_pointers_need_an_earlier_message(text: str, needs_context: bool) -> None:
    assert understand(text).needs_context is needs_context


@pytest.mark.parametrize(
    ("text", "meaning"),
    [
        ("Yes, please.", "yes"),
        ("haan ji, kar do", "yes"),
        ("theek hai", "yes"),
        ("save it", "yes"),
        ("No thanks", "no"),
        ("nahi, mat karo", "no"),
        ("मत करो", "no"),
        ("yes but not now", "unclear"),
        ("haan lekin baad mein", "unclear"),
        ("ha ha ha", ""),
        ("Tell me a joke", ""),
        ("Do you like tea?", ""),
        ("no, my exam is on Tuesday", ""),
    ],
)
def test_only_a_plain_yes_is_a_yes(text: str, meaning: str) -> None:
    assert confirmation(text) == meaning


@pytest.mark.parametrize(
    ("text", "unfinished"),
    [
        ("Explain Python and", True),
        ("मुझे चाय और", True),
        ("Usne bola ki", True),
        ("mujhe lagta hai ki", True),
        ("matlab", True),
        ("I was thinking...", True),
        ("Iska kya matlab", False),
        ("इसका क्या मतलब", False),
        ("Rahul ki", False),
        ("Explain Python.", False),
        ("Open YouTube,", False),
        ("And?", False),
        ("", False),
    ],
)
def test_unfinished_speech(text: str, unfinished: bool) -> None:
    assert is_unfinished(text) is unfinished


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("42.\n", ["42."]),
        ("42. That's the answer.", ["42. That's the answer."]),
        ("It costs Rs. 500 today. Good.", ["It costs Rs. 500 today.", "Good."]),
        ("Prof. Rao came. St. Mary is near.", ["Prof. Rao came.", "St. Mary is near."]),
        ("The U.S. Army is big. Yes.", ["The U.S. Army is big.", "Yes."]),
        ("Come at 5 p.m. tomorrow. Bye.", ["Come at 5 p.m. tomorrow.", "Bye."]),
        ("Come at 5 p.m. Bring tea.", ["Come at 5 p.m.", "Bring tea."]),
        ("No. That is wrong.", ["No.", "That is wrong."]),
        ("मैं ठीक हूँ। तुम कैसे हो?", ["मैं ठीक हूँ।", "तुम कैसे हो?"]),
        ("- **One**\n- Two 😀\n", ["One", "Two"]),
    ],
)
def test_sentences_for_speech(text: str, spoken: list[str]) -> None:
    assert list(sentences([text])) == spoken
    assert list(sentences(text)) == spoken, "the same if it arrives letter by letter"


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("See [Python, the docs](https://python.org/x) now.", ["See Python, the docs now."]),
        ("Hi, I can help. Bye.", ["Hi, I can help.", "Bye."]),
        ("It costs 1,500 rupees today.", ["It costs 1,500 rupees today."]),
        ("Imagine you have a sorted list and you look for one.",
         ["Imagine you have a sorted list", "and you look for one."]),
        ("मैं तुम्हारे साथ हूँ, बताओ क्या हुआ।", ["मैं तुम्हारे साथ हूँ,", "बताओ क्या हुआ।"]),
        ("ठीक है, अगर तुम बहुत सारे heavy software चला रहे हो और RAM कम है।",
         ["ठीक है,", "अगर तुम बहुत सारे heavy software चला रहे हो", "और RAM कम है।"]),
        ("That is a good question. One long part, and another part.",
         ["That is a good question.", "One long part, and another part."]),
    ],
)  # fmt: skip
def test_only_the_first_sentence_is_cut_at_a_pause(text: str, spoken: list[str]) -> None:
    assert list(sentences([text], quick_start=True)) == spoken
    assert list(sentences(text, quick_start=True)) == spoken


def test_symbols_are_spoken_as_words() -> None:
    assert speakable("It costs $5, not €6.50.") == "It costs 5 dollars, not 6.50 euros."
    assert speakable("₹1,500 है", hindi=True) == "1,500 रुपये है"
    assert speakable("5 × 3 = 15") == "5 times 3 = 15"
    assert speakable("C# at 20°C, a < b") == "C sharp at 20 degrees Celsius, a is less than b"


@pytest.mark.parametrize(
    "text",
    [
        "Mic off.", "Mic off", "mike off", "Sam, mic off please", "Okay. Mic off. Mic off.",
        "turn off the mic", "Turn your microphone off now", "mute", "mute the mic",
        "stop listening", "don't listen to me", "mic band karo", "Accha Sam mic off kar do",
        "theek hai, mic ko band kar do", "mat suno", "sunna band karo", "माइक बंद करो",
        "अच्छा, माइक ऑफ कर दो।", "मुझे मत सुनो", "Mic off?", "Chup. Mic off.",
        "Mic off, miss laga di, wali uske andar dhyan lagna. Hain? Haan.",
    ],
)  # fmt: skip
def test_requests_to_close_the_microphone(text: str) -> None:
    assert wants_quiet(text) is Quiet.MIC_OFF


@pytest.mark.parametrize(
    "text",
    [
        "", "okay", "Sam", "chup", "my mic is off", "is the mic off", "why is the mic off",
        "how do I turn off the mic in Zoom", "don't turn off the mic", "mic off mat karo",
        "mic band kyun hai", "mic on", "turn on the mic", "turn off the light",
        "stop listening to sad songs", "mic off and tell me a story", "mute button kahan hai",
        "माइक बंद मत करो", "पंखा बंद करो", "मेरी बात सुनो",
    ],
)  # fmt: skip
def test_other_talk_leaves_the_microphone_alone(text: str) -> None:
    assert wants_quiet(text) is not Quiet.MIC_OFF


@pytest.mark.parametrize(
    "text",
    [
        "Chup.", "chup ho jao", "Arey yaar, chup raho", "Sam, chup chup", "Chop. Chop.",
        "be quiet", "Shut up!",
        "Okay stop.", "stop talking please", "Bas, bolna band karo", "चुप", "अब चुप हो जाओ।",
    ],
)  # fmt: skip
def test_requests_to_be_quiet(text: str) -> None:
    assert wants_quiet(text) is Quiet.PAUSE


@pytest.mark.parametrize(
    "text",
    [
        "", "okay", "chup kyun ho", "woh chup hai", "main chup hoon", "don't stop",
        "stop the music", "how do I stop smoking", "quiet place movie",
        "chup mat raho", "वह चुप है", "bus stop", "chop the onions",
        "he told me to shut up", "Chup. Woh kya bol raha hai?",
    ],
)  # fmt: skip
def test_other_talk_goes_on(text: str) -> None:
    assert wants_quiet(text) is None
