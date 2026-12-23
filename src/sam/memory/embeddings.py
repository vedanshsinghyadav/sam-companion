"""Offline embedding provider interface and `hashed_ngram_v1` for SAM V3 (M4).

HONEST LIMITATION:
`hashed_ngram_v1` computes L2-normalized **lexical / subword** similarity vectors
using signed feature hashing over Unicode word tokens and 3-5 char n-grams.
It works offline with zero model downloads for English, Hindi (Devanagari), and
Hinglish, but it is **NOT** deep neural semantic understanding (for example, it
cannot equate unrelated synonyms like "car" and "automobile").
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from sam.memory.errors import MemoryValidationError

DEFAULT_EMBEDDING_DIM = 256
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def validate_vector(
    vector: object,
    *,
    expected_dim: int | None = None,
) -> tuple[float, ...]:
    """Validate that `vector` is a non-empty finite numeric sequence."""
    if not isinstance(vector, (list, tuple)) or len(vector) == 0:
        raise MemoryValidationError("Vector must be a non-empty list or tuple of numbers.")
    if expected_dim is not None and len(vector) != expected_dim:
        raise MemoryValidationError(
            f"Vector dimension mismatch: got {len(vector)}, expected {expected_dim}."
        )
    out: list[float] = []
    for item in vector:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise MemoryValidationError("Vector elements must be finite real numbers.")
        val = float(item)
        if not math.isfinite(val):
            raise MemoryValidationError("Vector elements must be finite (no NaN or Inf).")
        out.append(val)
    return tuple(out)


def normalize_vector(
    vector: Sequence[float],
    *,
    expected_dim: int | None = None,
) -> tuple[float, ...]:
    """Validate and L2-normalize a vector (returns zeros for an all-zero vector)."""
    checked = validate_vector(vector, expected_dim=expected_dim)
    norm_sq = sum(x * x for x in checked)
    if norm_sq == 0.0:
        return tuple(0.0 for _ in checked)
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return tuple(x * inv_norm for x in checked)


def cosine_similarity(
    vec_a: Sequence[float],
    vec_b: Sequence[float],
) -> float:
    """Compute cosine similarity in [-1.0, 1.0] with strict validation."""
    a = validate_vector(vec_a)
    b = validate_vector(vec_b, expected_dim=len(a))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Pluggable offline/local embedding provider interface."""

    provider_id: str
    model_id: str
    algorithm_version: str
    dim: int
    is_neural: bool

    def embed(self, text: str) -> tuple[float, ...]:
        """Convert input text into a normalized finite vector of length `dim`."""
        ...


class HashedNgramEmbedder:
    """Deterministic offline lexical/subword embedder (`hashed_ngram_v1`).

    Uses signed BLAKE2b feature hashing over Unicode word tokens and 3-5 char
    n-grams. Zero model downloads, zero GPU usage, constant tiny memory footprint.
    """

    provider_id: str = "sam_local_hashed_ngram"
    model_id: str = "hashed_ngram_v1"
    algorithm_version: str = "1.0.0"
    is_neural: bool = False

    def __init__(self, *, dim: int = DEFAULT_EMBEDDING_DIM) -> None:
        if isinstance(dim, bool) or not isinstance(dim, int) or dim < 16 or dim > 4096:
            raise MemoryValidationError("Embedding dimension must be an integer in [16, 4096].")
        self.dim = dim

    def _hash_feature(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        raw = int.from_bytes(digest, byteorder="little", signed=False)
        bucket = raw % self.dim
        sign = 1.0 if ((raw >> 63) & 1) == 0 else -1.0
        return bucket, sign

    def embed(self, text: str) -> tuple[float, ...]:
        """Return an L2-normalized lexical/subword vector for `text`."""
        if not isinstance(text, str):
            raise MemoryValidationError("Embedding input text must be a string.")
        cleaned = unicodedata.normalize("NFKC", text).casefold().strip()
        if not cleaned:
            raise MemoryValidationError("Embedding input text must be non-empty.")

        buckets = [0.0] * self.dim
        words = _WORD_RE.findall(cleaned)
        if not words:
            words = [cleaned]

        # Word tokens carry slightly higher weight than subword n-grams.
        for word in words:
            idx, sign = self._hash_feature(f"w:{word}")
            buckets[idx] += 1.5 * sign
            padded = f"<{word}>"
            for n in (3, 4, 5):
                if len(padded) < n:
                    continue
                for i in range(len(padded) - n + 1):
                    gram = padded[i : i + n]
                    g_idx, g_sign = self._hash_feature(f"c{n}:{gram}")
                    buckets[g_idx] += 1.0 * g_sign

        return normalize_vector(buckets, expected_dim=self.dim)
