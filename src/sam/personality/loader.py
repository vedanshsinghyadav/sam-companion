"""Read-only Personality Constitution loader with fail-closed SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sam.core.errors import PersonalityIntegrityError

# Updated right after finalizing constitution.json (Rev 2.0) and locked under test.
EXPECTED_CONSTITUTION_SHA256 = (
    "c0fc7d3e19fbd02bd38a0fea07aecca053ca8c1af02de2c53bcefef804c0f5eb"
)
DEFAULT_CONSTITUTION_PATH = Path(__file__).with_name("constitution.json")

_REQUIRED_FIELDS = (
    "constitution_id",
    "revision",
    "final_identity_rule",
    "ai_transparency",
    "roles",
    "core_traits",
    "independent_thinking",
    "languages",
    "modes",
    "emotional_expressions",
    "voice_direction",
    "boundaries",
)


def compute_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest using LF-normalized UTF-8 bytes."""
    normalized = path.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()


@dataclass(frozen=True, slots=True)
class PersonalityConstitution:
    """Immutable in-memory representation of SAM's core identity."""

    constitution_id: str
    revision: str
    sha256: str
    final_identity_rule: str
    roles: tuple[str, ...]
    core_traits: tuple[str, ...]
    independent_thinking: tuple[str, ...]
    languages: tuple[str, ...]
    modes: MappingProxyType[str, str]
    emotional_expressions: tuple[str, ...]
    boundaries: tuple[str, ...]
    voice_direction: MappingProxyType[str, Any]
    ai_transparency: MappingProxyType[str, Any]

    def get_mode_description(self, mode: str) -> str:
        """Return the description for a valid personality_mode or raise ValueError."""
        if mode not in self.modes:
            valid = ", ".join(sorted(self.modes.keys()))
            raise ValueError(f"Unknown personality_mode '{mode}'. Valid modes: {valid}.")
        return self.modes[mode]

    def summary(self, *, active_mode: str = "companion") -> dict[str, object]:
        return {
            "constitution_id": self.constitution_id,
            "revision": self.revision,
            "sha256": self.sha256,
            "integrity_verified": True,
            "final_identity_rule": self.final_identity_rule,
            "is_ai": bool(self.ai_transparency.get("is_ai", True)),
            "core_trait_count": len(self.core_traits),
            "role_count": len(self.roles),
            "available_modes": sorted(self.modes.keys()),
            "active_mode": active_mode,
            "active_mode_description": self.modes.get(active_mode, ""),
            "languages": list(self.languages),
        }


class PersonalityLoader:
    """Loads and verifies SAM's read-only Personality Constitution (fail-closed)."""

    def __init__(
        self,
        manifest_path: Path | None = None,
        *,
        expected_sha256: str | None = None,
    ) -> None:
        self.manifest_path = manifest_path or DEFAULT_CONSTITUTION_PATH
        self.expected_sha256 = (
            EXPECTED_CONSTITUTION_SHA256 if expected_sha256 is None else expected_sha256
        )

    def load(self) -> PersonalityConstitution:
        """Read, hash-verify, validate, and freeze the Constitution."""
        if not self.manifest_path.exists():
            raise PersonalityIntegrityError(
                f"Personality Constitution file is missing: '{self.manifest_path}'."
            )

        try:
            actual_hash = compute_sha256(self.manifest_path)
        except OSError as exc:
            raise PersonalityIntegrityError(
                f"Cannot read Personality Constitution file: {exc}"
            ) from exc

        if actual_hash != self.expected_sha256:
            raise PersonalityIntegrityError(
                "Personality Constitution integrity check FAILED (SHA-256 mismatch). "
                "Entering safe read-only diagnostic mode."
            )

        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PersonalityIntegrityError(
                f"Personality Constitution JSON is malformed: {exc}"
            ) from exc

        if not isinstance(raw, dict):
            raise PersonalityIntegrityError("Personality Constitution root must be a JSON object.")

        missing = [field for field in _REQUIRED_FIELDS if field not in raw]
        if missing:
            raise PersonalityIntegrityError(
                f"Personality Constitution missing required fields: {missing}"
            )

        modes = raw["modes"]
        if not isinstance(modes, dict) or not modes:
            raise PersonalityIntegrityError("Personality Constitution 'modes' must be non-empty.")

        ai_transparency = raw["ai_transparency"]
        if not isinstance(ai_transparency, dict) or ai_transparency.get("is_ai") is not True:
            raise PersonalityIntegrityError(
                "Personality Constitution must explicitly disclose is_ai = true."
            )

        voice_direction = raw["voice_direction"]
        if not isinstance(voice_direction, dict):
            raise PersonalityIntegrityError("voice_direction must be an object.")

        return PersonalityConstitution(
            constitution_id=str(raw["constitution_id"]),
            revision=str(raw["revision"]),
            sha256=actual_hash,
            final_identity_rule=str(raw["final_identity_rule"]),
            roles=tuple(str(x) for x in raw["roles"]),
            core_traits=tuple(str(x) for x in raw["core_traits"]),
            independent_thinking=tuple(str(x) for x in raw["independent_thinking"]),
            languages=tuple(str(x) for x in raw["languages"]),
            modes=MappingProxyType({str(k): str(v) for k, v in modes.items()}),
            emotional_expressions=tuple(str(x) for x in raw["emotional_expressions"]),
            boundaries=tuple(str(x) for x in raw["boundaries"]),
            voice_direction=MappingProxyType(dict(voice_direction)),
            ai_transparency=MappingProxyType(dict(ai_transparency)),
        )
