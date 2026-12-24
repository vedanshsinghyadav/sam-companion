"""The link to SAM's encrypted memory (V3): approved notes in, nothing out without a yes."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sam.companion.cues import Confidence, read_cues
from sam.core.errors import SamError
from sam.memory.manager import MemoryManager
from sam.memory.models import MemoryPayload, MemoryRecord, contains_secret_like_material

logger = logging.getLogger("sam.conversation")

MAX_NOTE_CHARS = 300
# Measured with 10 notes: 9 of 10 questions found their note, and most other talk found none.
_MIN_SCORE = 0.21
# Notes are repeated aloud and given to the language model, so logins and card numbers do not
# belong there. V3 itself refuses only machine-made keys. Any note that mentions a login is
# refused: in "mera password sunshine hai" nothing else shows which word is the password.
_LOGIN_RE = re.compile(
    r"\b(?:pass ?words?|pass ?codes?|pass ?phrases?|passwd|pins?(?! ?code)|otps?|cvv|cvc|"
    r"(?:security|login|verification|recovery|backup|secret) codes?|(?:recovery|seed) phrases?|"
    r"(?:api|secret|private|access) keys?|"
    r"(?:card|account|aadh?aa?r|pan) (?:number|no|nambar))\b|"
    r"पास ?वर्ड|पास ?कोड|ओ ?टी ?पी|सी ?वी ?वी|(?:^|\s)पिन(?=\s|$)(?! ?कोड)|"
    r"(?:कार्ड|खाता|अकाउंट|आधार|पैन) (?:नंबर|नम्बर|संख्या)",
    re.IGNORECASE,
)
_LONG_NUMBER_RE = re.compile(r"(?:\d[ ./-]?){12,}")


def is_secret(text: str) -> bool:
    """True if the text is about a login, or holds a card-like number or a machine-made key."""
    return bool(
        contains_secret_like_material(text)
        or _LONG_NUMBER_RE.search(text)
        or _LOGIN_RE.search(text)
    )


PREFERENCE, FEELING, OTHER = "preference", "feeling", "conversation"
_LASTING_RE = re.compile(
    r"\bmy (?:name|nickname|birthday|favou?rite|hobby|hobbies|job|work|language)\b|\bcall me\b|"
    r"\bi(?:'m| am) (?:from|a|an|allergic|vegetarian|vegan)\b|\bi (?:\w+ )?(?:like|love|enjoy|"
    r"prefer|hate|dislike|speak|live|work|study)\b|\bi (?:don'?t|do not) (?:like|eat|drink|want)\b|"
    r"\bmer[aie] (?:naam|birthday|janamdin|favou?rite|pasand|kaam)\b|\bmujhe\b.*\b(?:pasand|"
    r"nafrat|accha lagta|achha lagta|allergy)\b|\bmain\b.*\b(?:rehta|rehti|padhta|padhti|"
    r"karta|karti|khata|khati|peeta|peeti)\b|मेर[ाीे] (?:नाम|जन्मदिन|पसंद|काम)|"
    r"मुझे .*(?:पसंद|नफ़रत|नफरत|एलर्जी)|मैं .*(?:रहता|रहती|पढ़ता|पढ़ती|करता|करती)",
    re.IGNORECASE,
)
_FOR_NOW_RE = re.compile(
    r"\b(?:today|now|tonight|at the moment|this (?:week|morning|evening)|these days|aaj|abhi|"
    r"filhaal|aajkal)\b|आज|अभी|फ़िलहाल|फिलहाल",
    re.IGNORECASE,
)


def kind_of(note: str) -> str:
    """Tell lasting facts about the user from moods that pass. Both are saved only on a yes."""
    reading = read_cues(note)
    felt = any(cue.confidence >= Confidence.LIKELY for cue in reading.cues)
    lasting = bool(_LASTING_RE.search(note))
    if reading.crisis or (felt and (not lasting or _FOR_NOW_RE.search(note))):
        return FEELING
    return PREFERENCE if lasting else OTHER


@dataclass(frozen=True, slots=True)
class Saved:
    ok: bool
    reason: str = ""  # `incognito`, `not_set_up`, `secret`, or `failed`.


class MemoryLink:
    """Reads only notes the user approved, never those marked sensitive.

    A memory problem never stops a conversation: SAM then answers without her notes.
    """

    def __init__(
        self, manager: MemoryManager | None, *, enabled: Callable[[], bool] = lambda: True
    ) -> None:
        """`enabled` is asked at every use, so turning memory off works at once."""
        self._manager = manager
        self._enabled = enabled

    def available(self) -> str:
        """Return `ready`, or why memory is not used. Creates and unlocks nothing."""
        if self._manager is None or not self._enabled():
            return "off"
        if self._manager.incognito:
            return "incognito"
        if not self._manager.is_open and not self._manager.envelope_path.is_file():
            return "not_set_up"
        return "ready"

    def recall(self, query: str, *, limit: int = 3) -> list[str]:
        if self.available() != "ready" or self._manager is None:
            return []
        try:
            found = self._manager.search(query, top_k=limit * 3, min_score=_MIN_SCORE)
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be read (%s).", type(exc).__name__)
            return []
        # A mood from another day is never brought up unasked.
        return _notes(
            result.record
            for result in found
            if result.lexical_score > 0 and result.record.payload.category != FEELING
        )[:limit]

    def about_user(self, *, limit: int = 5) -> list[str]:
        """Return the newest lasting facts that the user asked SAM to remember."""
        if self.available() != "ready" or self._manager is None:
            return []
        try:
            records = self._manager.list_active(limit=100)
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be read (%s).", type(exc).__name__)
            return []
        return _notes(r for r in records if r.payload.category == PREFERENCE)[:limit]

    def find(self, what: str) -> tuple[str, str] | None:
        """Return the id and text of the saved note that fits best.

        Both are empty if no note fits. None means that memory could not be read.
        """
        if self.available() != "ready" or self._manager is None:
            return None
        try:
            found = self._manager.search(what, top_k=5, min_score=_MIN_SCORE)
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be read (%s).", type(exc).__name__)
            return None
        for result in found:
            if result.lexical_score > 0 and (notes := _notes([result.record])):
                return result.record.memory_id, notes[0]
        return "", ""

    def forget(self, memory_id: str) -> bool:
        """Delete one note for good. Call this only after the user said yes to its text."""
        if self.available() != "ready" or self._manager is None:
            return False
        try:
            return self._manager.delete(memory_id).status in ("deleted", "not_found")
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be changed (%s).", type(exc).__name__)
            return False

    def everything(self, *, limit: int = 10) -> list[str] | None:
        """Return notes to show to the user, or None if memory cannot be read."""
        if self.available() != "ready" or self._manager is None:
            return None
        try:
            return _notes(self._manager.list_active(limit=limit * 3))[:limit]
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be read (%s).", type(exc).__name__)
            return None

    def save(self, text: str) -> Saved:
        """Store one note. Call this only after the user said yes to exactly this text."""
        state = self.available()
        if state != "ready" or self._manager is None:
            return Saved(False, state)
        if is_secret(text):
            return Saved(False, "secret")
        try:
            self._manager.create(
                MemoryPayload(text=text, category=kind_of(text), source="conversation"),
                tier="long_term",
                user_approved=True,
            )
        except (SamError, OSError) as exc:
            logger.warning("Memory could not be saved (%s).", type(exc).__name__)
            return Saved(False, "failed")
        return Saved(True)


def _notes(records: Iterable[MemoryRecord]) -> list[str]:
    return [
        record.payload.text[:MAX_NOTE_CHARS]
        for record in records
        if record.user_approved
        and record.privacy_level == "private"
        and not is_secret(record.payload.text)  # `sam memory create` accepts such notes.
    ]
