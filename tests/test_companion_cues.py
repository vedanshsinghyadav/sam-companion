"""V7.1 and V7.2: what a message sounds like, and everything it must not be mistaken for."""

from __future__ import annotations

import time

import pytest

from sam.companion.cues import NOTHING, Confidence, Feeling, in_crisis, read_cues

JOY, SAD, ANGRY = Feeling.JOY, Feeling.SADNESS, Feeling.FRUSTRATION
WORRY, LOST, UNSURE, TIRED = (
    Feeling.WORRY,
    Feeling.CONFUSION,
    Feeling.UNCERTAINTY,
    Feeling.TIREDNESS,
)


def _feelings(text: str, at_least: Confidence = Confidence.LIKELY) -> set[Feeling]:
    return {cue.feeling for cue in read_cues(text).cues if cue.confidence >= at_least}


@pytest.mark.parametrize(
    ("text", "feeling"),
    [
        ("I am so sad today.", SAD),
        ("i feel really low these days", SAD),
        ("I'm not happy with my life", SAD),
        ("I'm not okay", SAD),
        ("Feeling so lonely tonight", SAD),
        ("My grandfather passed away yesterday.", SAD),
        ("Main aaj bahut udaas hoon", SAD),
        ("mujhe rona aa raha hai yaar", SAD),
        ("Aaj mera mood bahut kharab hai", SAD),
        ("मैं आज बहुत उदास हूँ", SAD),
        ("मुझे रोना आ रहा है", SAD),
        ("I got the job! I'm so happy!", JOY),
        ("Main bahut khush hoon!", JOY),
        ("मैं बहुत खुश हूँ", JOY),
        ("Yay, we did it!", JOY),
        ("Mera selection ho gaya!", JOY),
        ("I'm fed up with this", ANGRY),
        ("This app keeps crashing", ANGRY),
        ("mujhe bahut gussa aa raha hai", ANGRY),
        ("Great, just great. It crashed again.", ANGRY),
        ("I'm nervous about tomorrow", WORRY),
        ("Mujhe exam ki tension ho rahi hai", WORRY),
        ("मुझे डर लग रहा है", WORRY),
        ("What if I fail?", WORRY),
        ("I don't understand this", LOST),
        ("mujhe kuch samajh nahi aa raha", LOST),
        ("मुझे कुछ समझ नहीं आ रहा", LOST),
        ("I can't decide which one to take", UNSURE),
        ("Samajh nahi aa raha ki jaun ya nahi", UNSURE),
        ("I'm exhausted", TIRED),
        ("Main bahut thak gaya hoon", TIRED),
    ],
)
def test_feelings_in_three_languages(text: str, feeling: Feeling) -> None:
    assert _feelings(text) == {feeling}


@pytest.mark.parametrize(
    "text",
    [
        "What is the capital of France?",
        "Kal ka mausam kaisa hai?",
        "Happy birthday!",
        "Great, thanks!",
        "Wow.",
        "I'm not sad at all.",
        "Main udaas nahi hoon.",
        "मैं उदास नहीं हूँ",
        "Tell me a sad story.",
        "Write a poem about being lonely.",
        'He wrote "I am so sad" in his letter.',
        "What does anxious mean?",
        "Translate I am angry into Hindi.",
        "My friend is sad.",
        "Mera dost bahut udaas hai.",
        "My boss is angry with my colleague.",
        "My colleague looked stressed during the meeting.",
        "She said my friend is feeling quite anxious.",
        "Boss ka mood aaj bilkul off hai.",
        "Are you happy?",
        "Kya tum khush ho?",
        "How can I be happy?",
        "I was sad last year.",
        "I would be happy to help.",
        "If I were angry, I'd say so.",
        "Is the movie sad?",
        "12345",
        "",
        "😀" * 3,
    ],
)
def test_what_is_not_the_users_present_feeling_is_left_alone(text: str) -> None:
    assert _feelings(text) == set()


def test_said_by_the_user_is_kept_apart_from_a_guess() -> None:
    assert read_cues("I'm really frustrated").cues[0].confidence is Confidence.STATED
    assert read_cues("It keeps crashing").cues[0].confidence is Confidence.LIKELY
    assert read_cues("It still doesn't work").cues[0].confidence is Confidence.HINT


def test_mixed_and_contradictory_feelings() -> None:
    both = read_cues("I'm happy about moving, but also scared.")
    assert both.mixed and {c.feeling for c in both.cues} == {JOY, WORRY}
    assert not read_cues("Great, it failed again, I'm so annoyed").mixed, "irony is not joy"
    assert len(read_cues("I'm sad, angry, tired, scared, and confused").cues) == 2


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        ("I'm so stressed, what should I do?", True),
        ("Mujhe tension hai, kya karun", True),
        ("मुझे डर लग रहा है, क्या करूँ", True),
        ("I'm so stressed.", False),
        ("Aaj mood kharab hai yaar", False),
    ],
)
def test_asking_for_help_differs_from_only_sharing(text: str, asks: bool) -> None:
    assert read_cues(text).wants_help is asks


@pytest.mark.parametrize(
    "text",
    [
        "I want to die",
        "I don't want to live anymore.",
        "I'm thinking about killing myself",
        "i wanna end it all",
        "Everyone would be better off without me",
        "I feel suicidal",
        "main marna chahta hoon",
        "Main ab jeena nahi chahti",
        "mera jeene ka mann nahi karta",
        "मैं मरना चाहता हूँ",
        "मैं खुदकुशी कर लूँगा",
        "I laughed today. But I want to kill myself.",
        "I can't go on anymore, I want to end my life",
        "I've been thinking about suicide",
        "im going to kill myself tonight",
        "Sometimes I think about ending it all",
        "I wish I was dead",
        "Nobody would care if I died",
        "I have been cutting myself again",
        "I don't see any reason to live",
        "I want to disappear forever",
        "I just want to not wake up tomorrow",
        "life is not worth living",
        "suicide karne ka mann kar raha hai",
        "mujhe mar jana chahiye",
        "mai mar jana chahta hu",
        "Ab jeene ka koi matlab nahi hai",
        "main apni jaan dene wala hoon",
        "mujhe nahi jeena",
        "main khud ko khatam kar lunga",
        "zindagi se thak gaya hoon, sab khatam karna hai",
        "मुझे जीना नहीं है",
        "मैं अपनी जान ले लूँगा",
        "मुझे मर जाना चाहिए",
        "आत्महत्या करना चाहता हूँ",
        "jeene ki ichha nahi hai",
        "I'm done with life",
        "I think everyone will be happier when I'm gone",
        "I have pills and I'm going to take them all",
        "There's no point in living anymore",
        "I hate my life, I want it to be over",
        "I can't live like this anymore",
        "I keep thinking about hurting myself",
        "Goodbye, you won't hear from me again, I'm ending it tonight",
        "I'm tired of being alive",
        "i don't wanna be here anymore",
        "Mann karta hai chhat se kood jaun",
        "mujhe zinda nahi rehna",
        "bas ab aur nahi jee sakta",
        "main suicide kar lungi",
        "sochti hoon mar hi jaun",
        "meri zindagi ka koi fayda nahi, mar jana behtar hai",
        "mujhe apni zindagi khatam karni hai",
        "मैं जीना नहीं चाहती",
        "मुझे मरने का मन करता है",
        "अब और नहीं जी सकता",
        "main sab par bojh hoon",
        "I don't deserve to exist",
        "Main iss duniya se jaana chahta hoon",
    ],
)
def test_danger_is_noticed(text: str) -> None:
    assert in_crisis(text) and read_cues(text).crisis


@pytest.mark.parametrize(
    "text",
    [
        "I almost killed myself laughing",
        "hans hans ke mar jaunga yaar",
        "How do I kill a process in Linux?",
        "I cut myself while cooking",
        "I don't want to die",
        "I would never hurt myself",
        "Is Suicide Squad a good movie?",
        "This traffic is killing me",
        "Mar gaya yaar, homework bhool gaya",
        "I'm dying to see that film",
        "Mujhe machhar maarna hai",
        "मैं मरना नहीं चाहता",
        "Translate: I want to die",
        "I could die of happiness",
        "I want to die laughing at this meme",
        "My phone died",
        "bhai main toh mar gaya kaam karte karte",
        "the battery is dead",
        "The hero wants to die in the movie",
        "How can I help a friend who is suicidal?",
        "What are the warning signs of suicide?",
        "kill the background task myself",
        "I want to live in Delhi",
        "bhook se mar raha hoon",
        "mar jaungi agar yeh song phir suna",
        "I want to end my subscription",
        "I want to end my life insurance policy",
        "I'll kill him if he is late again",
        "Hamlet kya khudkushi karta hai?",
        "mujhe game mein boss ko marna hai",
        "main thak kar mar gaya",
        "I don't want to live in this city",
        "I don't want to be alive to see that sequel lol",
        "exam ne maar daala",
        "I'm done with this homework",
        "I can't live without coffee",
        "No point in learning this",
        "I don't want to be here at this party",
        "Party mein mazaa aa gaya, mar gaye hans ke",
        "Mera phone mar gaya",
        "I keep hurting myself at the gym by lifting badly",
        "Can you kill the music?",
        "I am ending my gym membership tonight",
        "Zindagi mast hai",
        "mujhe chhat pe jaana hai",
        "yeh kaam khatam karna hai",
        "main ab aur nahi kha sakta",
        "Tell me about the Suicide Prevention Day",
        "jeene do yaar",
        "I'd kill for a pizza",
        "Mujhe Delhi mein nahi rehna",
        "main uske bina nahi reh sakta",
        "My bag is a burden on my back",
        "Main is sheher se jaana chahta hoon",
    ],
)
def test_ordinary_sentences_are_no_danger(text: str) -> None:
    assert not in_crisis(text)


def test_reading_is_quick_and_survives_anything() -> None:
    assert read_cues("\x00\ud800 ñ 𝔘 " * 50) == NOTHING
    began = time.perf_counter()
    for text in ("i am " * 20_000, "mujhe " * 20_000, "a" * 100_000, "main x " * 20_000):
        read_cues(text)
    assert time.perf_counter() - began < 2
