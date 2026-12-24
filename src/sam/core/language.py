"""Tell Hindi, English, and Hinglish text apart, in Devanagari or in English letters."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Common Hindi words written in English letters that are not also English words.
_ROMAN_HINDI_LIST = (
    "aaj aap aapka aapke aapki aapko aage aaya aayi ab abhi accha acchi achha achhi agar "
    "agla apna apne apni arre aur baad baat bahut baje bas bata batao batana bhai bhi "
    "bilkul bolo bolna chahiye chal chalo chahta chahti dekho dena dijiye diya dono dosra "
    "doosra ek gaya gayi ghar haan hai hain hoga hogi hona hoon hota hoti hu hun "
    "humein iska iske iski isko isse jaise jaldi jata jati ka kab kabhi kafi kaha kahan "
    "kaisa kaise kaisi kal kar karna karne karo karta karti karte kaun kaunsa kaunsi ke ki "
    "kis kisi kitna kitne kitni kiya ko koi kuch kya kyu kyun kyon kyunki laana lekin liye "
    "matlab mein mera meri mujhe mujhko nahi nahin namaste naya nayi phir raha rahe rahi "
    "rakhna sab sakta sakte sakti samajh samjha samjhao samjhaiye shaam shukriya subah "
    "sunao suno tha thi thoda theek toh tum tumhara tumhari tumhe tumne unka uska uske uski "
    "usko wala wale wali woh yaad yaar yeh zyada"
)
_ROMAN_HINDI = frozenset(_ROMAN_HINDI_LIST.split())
_ENGLISH_LIST = (
    "a about an and are can could did do does explain for from give good hello help how i "
    "in is it its me my of on please should tell thanks that the their them these they "
    "this to was we were what when where which who why will with would you your"
)
_ENGLISH = frozenset(_ENGLISH_LIST.split())
_LATIN_WORD_RE = re.compile(r"[a-z]+")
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


def has_roman_hindi(text: str) -> bool:
    return any(word in _ROMAN_HINDI for word in _LATIN_WORD_RE.findall(text.lower()))


def detect_language(text: str) -> Language | None:
    """Return the language of `text`, or None when it could be any, such as "ok" or "Python"."""
    latin = _LATIN_WORD_RE.findall(text.lower())
    if _DEVANAGARI_WORD_RE.search(text):
        return Language("hinglish" if latin else "hindi", devanagari=True)
    hindi = sum(word in _ROMAN_HINDI for word in latin)
    if hindi:
        return Language("hindi" if hindi == len(latin) else "hinglish")
    if len(latin) >= 4 or any(word in _ENGLISH for word in latin):
        return Language("english")
    return None
