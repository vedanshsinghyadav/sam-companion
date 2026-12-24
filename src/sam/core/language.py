"""Tell Hindi, English, and Hinglish text apart, in Devanagari or in English letters."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Common Hindi words written in English letters that are not also English words.
_ROMAN_HINDI_LIST = (
    "aage aaj aap aapka aapke aapki aapko aaya aayi ab abhi accha acchi achha achhi agar agla "
    "apna apne apni arre aur baad baat bahut bajao baje bas bata batana batao bhai bhi bilkul "
    "bolna bolo bulao chahiye chahta chahti chal chalao chalo darwaza dekho dena dijiye dikhao "
    "diya dono doosra ek gaana gaya gayi ghar haan hai hain hoga hogi hona hoon hota hoti hu "
    "humein hun iska iske iski isko isse jaise jaldi jata jati ka kab kabhi kafi kaha kahan "
    "kaisa kaise kaisi kal kar karna karne karo karta karte karti kaun kaunsa kaunsi ke khana "
    "khaya kholo ki kis kisi kitna kitne kitni kiya ko koi kuch kya kyon kyu kyun kyunki laana "
    "lagao lekin likho liye matlab mausam mein mera meri mujhe mujhko nahi nahin namaste naya "
    "nayi paani padho phir raha rahe rahi rakhna roko ruko sab sakta sakte sakti samajh samjha "
    "samjhaiye samjhao shaam shukriya subah sunao suno tha theek thi thoda toh tum tumhara "
    "tumhari tumhe tumne unka uska uske uski usko wala wale wali woh yaad yaar yeh zyada"
)
_ROMAN_HINDI = frozenset(_ROMAN_HINDI_LIST.split())
_ENGLISH_LIST = (
    "a about an and are can could did do does explain for from give good hello help how i "
    "in is it its me my of on please should tell thanks that the their them these they "
    "this to was we were what when where which who why will with would you your"
)
_ENGLISH = frozenset(_ENGLISH_LIST.split())
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")
_DEVANAGARI_WORD_RE = re.compile(r"[\u0900-\u0963\u0966-\u097f]+")


@dataclass(frozen=True, slots=True)
class Language:
    """`name` is `hindi`, `english`, or `hinglish`; `devanagari` is the script of the Hindi."""

    name: str
    devanagari: bool = False

    @property
    def code(self) -> str:
        """`hi` or `en`, as the voice engines use it."""
        return "en" if self.name == "english" else "hi"


def _latin_words(text: str) -> list[str]:
    """Words in small letters, without names: "Call Abhi" is not Hindi, "abhi call karo" is."""
    words = _LATIN_WORD_RE.finditer(text)
    return [
        word.group().lower()
        for word in words
        if not (word.group().istitle() and text[: word.start()].rstrip()[-1:].isalnum())
    ]


def has_roman_hindi(text: str) -> bool:
    return any(word in _ROMAN_HINDI for word in _latin_words(text))


def detect_language(text: str) -> Language | None:
    """Return the language of `text`, or None when it could be any, such as "ok" or "Python"."""
    latin = _latin_words(text)
    english = sum(word in _ENGLISH for word in latin)
    if devanagari := len(_DEVANAGARI_WORD_RE.findall(text)):
        if devanagari == 1 and english >= 2:  # "What does नमस्ते mean?"
            return Language("english")
        return Language("hinglish" if latin else "hindi", devanagari=True)
    hindi = sum(word in _ROMAN_HINDI for word in latin)
    if hindi == 1 and english >= 3:  # "What is the meaning of namaste?"
        return Language("english")
    if hindi:
        return Language("hindi" if hindi == len(latin) else "hinglish")
    if len(latin) >= 4 or english:
        return Language("english")
    return None
