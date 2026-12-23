"""Validated data models and AAD construction for SAM V3 SQLite memory store."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sam.memory.errors import MemoryValidationError

MEMORY_SCHEMA_VERSION = 1

ALLOWED_TIERS = frozenset({"short_term", "long_term"})
ALLOWED_RETENTION = frozenset({"session", "ttl", "keep"})
ALLOWED_PRIVACY = frozenset({"private", "sensitive"})
ALLOWED_DELETE_STATES = frozenset({"active", "pending_delete"})
ALLOWED_RELATIONS = frozenset({"relates_to", "updates", "supersedes", "references"})

MAX_TEXT_CHARS = 16_384
MAX_SUMMARY_CHARS = 1_024
MAX_CATEGORY_CHARS = 64
MAX_SOURCE_CHARS = 64
MAX_TAG_CHARS = 48
MAX_TAGS = 20

_MEMORY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")
_SECRET_LIKE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(tz=UTC).isoformat()


def validate_memory_id(memory_id: str) -> str:
    """Validate a safe memory record identifier (prevents injection/path tricks)."""
    if not isinstance(memory_id, str) or not _MEMORY_ID_RE.match(memory_id):
        raise MemoryValidationError("Invalid memory_id format.")
    return memory_id


def validate_iso_utc(value: str | None, field_name: str) -> str | None:
    """Validate an optional ISO-8601 timestamp string."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise MemoryValidationError(f"{field_name} must be a non-empty ISO-8601 string or None.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise MemoryValidationError(f"{field_name} is not a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


def contains_secret_like_material(text: str) -> bool:
    """Detect obvious raw API keys or private key headers in user text."""
    return any(pattern.search(text) for pattern in _SECRET_LIKE_PATTERNS)


def build_memory_aad(
    *,
    schema_version: int,
    key_version: int,
    memory_id: str,
    tier: str,
    privacy_level: str,
) -> bytes:
    """Construct domain-separated AES-256-GCM AAD matching docs/V3_MEMORY_DESIGN.md."""
    return (
        f"mem|v{schema_version}|kv{key_version}|{memory_id}|{tier}|{privacy_level}"
    ).encode()


@dataclass(frozen=True, slots=True)
class MemoryPayload:
    """Encrypted memory payload (NEVER stored in plaintext or printed in repr)."""

    text: str = field(repr=False)
    category: str = field(default="general", repr=False)
    summary: str = field(default="", repr=False)
    tags: tuple[str, ...] = field(default=(), repr=False)
    source: str = field(default="user", repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise MemoryValidationError("Memory text must be a non-empty string.")
        if len(self.text) > MAX_TEXT_CHARS:
            raise MemoryValidationError(f"Memory text exceeds {MAX_TEXT_CHARS} characters.")
        if not isinstance(self.category, str) or not self.category.strip():
            raise MemoryValidationError("Memory category must be a non-empty string.")
        if len(self.category) > MAX_CATEGORY_CHARS:
            raise MemoryValidationError(f"Memory category exceeds {MAX_CATEGORY_CHARS} characters.")
        if not isinstance(self.summary, str) or len(self.summary) > MAX_SUMMARY_CHARS:
            raise MemoryValidationError(f"Memory summary exceeds {MAX_SUMMARY_CHARS} characters.")
        if not isinstance(self.source, str) or not self.source.strip():
            raise MemoryValidationError("Memory source must be a non-empty string.")
        if len(self.source) > MAX_SOURCE_CHARS:
            raise MemoryValidationError(f"Memory source exceeds {MAX_SOURCE_CHARS} characters.")
        if not isinstance(self.tags, (tuple, list)) or len(self.tags) > MAX_TAGS:
            raise MemoryValidationError(f"Memory tags must be a tuple/list of <= {MAX_TAGS} items.")
        cleaned_tags: list[str] = []
        for tag in self.tags:
            if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > MAX_TAG_CHARS:
                raise MemoryValidationError("Each tag must be a short non-empty string.")
            cleaned_tags.append(tag.strip())
        object.__setattr__(self, "tags", tuple(cleaned_tags))
        object.__setattr__(self, "category", self.category.strip())
        object.__setattr__(self, "source", self.source.strip())

    def to_canonical_bytes(self) -> bytes:
        """Serialize deterministically for AEAD encryption and keyed HMAC-SHA256."""
        data = {
            "text": self.text,
            "category": self.category,
            "summary": self.summary,
            "tags": list(self.tags),
            "source": self.source,
        }
        return json.dumps(
            data,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

    @classmethod
    def from_canonical_bytes(cls, raw: bytes) -> MemoryPayload:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MemoryValidationError("Decrypted memory payload is malformed JSON.") from exc
        if not isinstance(data, dict):
            raise MemoryValidationError("Decrypted memory payload root must be an object.")
        return cls(
            text=data.get("text", ""),
            category=data.get("category", "general"),
            summary=data.get("summary", ""),
            tags=tuple(data.get("tags", ())),
            source=data.get("source", "user"),
        )


@dataclass(frozen=True, slots=True)
class MemoryMetadata:
    """Minimal plaintext operational metadata (never includes content/category/tags)."""

    memory_id: str
    tier: str
    importance: float
    retention_policy: str
    expires_at: str | None
    user_approved: bool
    privacy_level: str
    delete_state: str
    key_version: int
    schema_version: int
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """Decrypted, integrity-verified memory record."""

    memory_id: str
    tier: str
    payload: MemoryPayload = field(repr=False)
    importance: float
    retention_policy: str
    expires_at: str | None
    user_approved: bool
    privacy_level: str
    delete_state: str
    key_version: int
    schema_version: int
    payload_hmac: bytes = field(repr=False)
    created_at: str
    updated_at: str

    @property
    def metadata(self) -> MemoryMetadata:
        return MemoryMetadata(
            memory_id=self.memory_id,
            tier=self.tier,
            importance=self.importance,
            retention_policy=self.retention_policy,
            expires_at=self.expires_at,
            user_approved=self.user_approved,
            privacy_level=self.privacy_level,
            delete_state=self.delete_state,
            key_version=self.key_version,
            schema_version=self.schema_version,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


def validate_record_options(
    *,
    tier: str,
    importance: float,
    retention_policy: str,
    expires_at: str | None,
    privacy_level: str,
) -> str | None:
    """Validate operational metadata fields and return normalized `expires_at`."""
    if tier not in ALLOWED_TIERS:
        raise MemoryValidationError(f"Invalid tier '{tier}'.")
    if isinstance(importance, bool) or not isinstance(importance, (int, float)):
        raise MemoryValidationError("Importance must be a number between 0.0 and 1.0.")
    if not (0.0 <= float(importance) <= 1.0):
        raise MemoryValidationError("Importance must be between 0.0 and 1.0.")
    if retention_policy not in ALLOWED_RETENTION:
        raise MemoryValidationError(f"Invalid retention_policy '{retention_policy}'.")
    if privacy_level not in ALLOWED_PRIVACY:
        raise MemoryValidationError(f"Invalid privacy_level '{privacy_level}'.")
    return validate_iso_utc(expires_at, "expires_at")
