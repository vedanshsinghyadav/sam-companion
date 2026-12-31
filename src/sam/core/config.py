"""Validated, atomic, backup-before-write configuration manager for SAM."""

from __future__ import annotations

import codecs
import copy
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sam.companion.modes import custom_mode_errors
from sam.core.errors import ConfigError
from sam.pc_control.policy import ACCESS, AREAS, CONFIRM, OPEN_APPS, SITE_RE

SCHEMA_VERSION = 1
KEPT_BACKUPS = 50  # Of the settings; the oldest ones go first.


class OneOf(frozenset[str]):
    """Allowed words. A list or an object in a damaged file is just not one of them."""

    def __contains__(self, item: object) -> bool:
        return isinstance(item, str) and super().__contains__(item)


ALLOWED_PERSONALITY_MODES = OneOf(
    {"companion", "best_friend", "assistant", "teacher", "researcher", "agent", "support"}
)
ALLOWED_RESOURCE_MODES = OneOf({"normal", "eco", "low_resource", "gaming_focus"})
ALLOWED_NETWORK_MODES = OneOf({"offline", "online_approved"})
ALLOWED_LANGUAGE_MIX = OneOf({"mirror", "english", "hindi", "hinglish"})
ALLOWED_WARMTH = OneOf({"reserved", "balanced", "warm"})
ALLOWED_PLAYFULNESS = OneOf({"off", "light", "moderate"})
ALLOWED_RESPONSE_LENGTH = OneOf({"concise", "adaptive", "expressive"})
ALLOWED_LOG_LEVELS = OneOf({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

ALLOWED_STT_BACKENDS = OneOf({"faster_whisper"})
ALLOWED_STT_LANGUAGES = OneOf({"auto", "hi", "en"})
ALLOWED_STT_DEVICES = OneOf({"cpu", "cuda"})
ALLOWED_STT_COMPUTE_TYPES = OneOf({"int8", "int8_float16", "float16", "float32"})
ALLOWED_TTS_BACKENDS = OneOf({"kokoro", "piper"})
ALLOWED_BARGE_IN = OneOf({"off", "wake_word", "speech"})
# Model and voice names become file names, so they must not contain path separators.
_VOICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_WAKE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}\Z")
_WAKE_PHRASE_KEYS = {"enabled", "text", "sounds", "threshold", "boost", "language", "model"}
_WAKE_RANGES = {
    "cooldown_seconds": (0, 30),
    "start_timeout_seconds": (1, 30),
    "end_silence_seconds": (0.5, 5),
    "max_command_seconds": (3, 60),
}
_CONVERSATION_RANGES = {
    "context_tokens": (2048, 32_768),
    "max_reply_tokens": (32, 2048),
    "temperature": (0, 2),
    "first_wait_seconds": (5, 300),
    "next_wait_seconds": (2, 120),
    "session_idle_minutes": (1, 1440),
    "keep_loaded_minutes": (0, 1440),
    "follow_up_seconds": (0, 30),
}
COMPANION_SWITCHES = ("notice_feelings", "adapt_answers", "adapt_voice")
COMPANION_CHOICES = {
    "intensity": ("subtle", "balanced", "expressive"),
    "address": ("neutral", "masculine", "feminine"),
}
AVATAR_SWITCHES = ("enabled", "always_on_top", "click_through", "animation", "idle_motion",
                   "lip_sync")  # fmt: skip
AVATAR_CHOICES = {
    "intensity": ("subtle", "balanced", "expressive"),
    "performance": ("auto", "smooth", "saver"),
}
DESKTOP_SWITCHES = ("close_to_tray", "listen_on_start", "free_memory_when_low")
DESKTOP_THEMES = ("auto", "light", "dark")
AVATAR_SIZES = (120, 1000)  # The same limits as in `sam.avatar.window`.
CHARACTER_NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,30}\Z")
_LOOPBACK_URL_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost|\[::1\]):(\d{1,5})/?\Z")
# Ollama passes messages for such models on to the internet.
_CLOUD_MODEL_RE = re.compile(r"[:-]cloud\Z", re.IGNORECASE)

# Security rule: never allow secrets/credentials to be stored in config/.
_FORBIDDEN_KEY_NAMES = frozenset(
    {"password", "passwd", "api_key", "apikey", "secret", "token", "private_key", "credential"}
)
_TIME_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "app": {
        "name": "SAM",
        "version": "1.1.0",
        "roadmap_version": "V11",
    },
    "modes": {
        "personality_mode": "companion",
        "resource_mode": "normal",
        "network_mode": "offline",
    },
    "personality": {
        "language_mix": "mirror",
        "warmth": "balanced",
        "playfulness": "moderate",
        "response_length": "adaptive",
        "quiet_hours": {
            "enabled": False,
            "start": "23:00",
            "end": "07:00",
        },
    },
    "logging": {
        "level": "INFO",
        "max_bytes": 1_048_576,
        "backup_count": 3,
        "redact_sensitive": True,
    },
    "resources": {
        "low_ram_free_mb": 2048,
        "eco_on_battery": True,
        "lazy_gpu_checks": True,
    },
    "modules": {
        "personality": {"enabled": True},
        "resources": {"enabled": True},
        "diagnostics": {"enabled": True},
        "memory": {"enabled": True},
        "voice": {"enabled": True},
        "conversation": {"enabled": True},
        "avatar": {"enabled": True},
        "pc_control": {"enabled": True},
    },
    "desktop": {
        "theme": "auto",
        "close_to_tray": False,
        "listen_on_start": False,
        "free_memory_when_low": True,
    },
    "memory": {
        "required": False,
        "incognito": False,
        "allow_short_term_persistence": False,
        "vector_dim": 256,
        "backup_retention": 5,
    },
    "voice": {
        "input_device": None,
        "output_device": None,
        "sample_rate": 16000,
        "max_record_seconds": 60,
        "press_enter_to_record": True,
        "stt": {
            "backend": "faster_whisper",
            "model": "small",
            "language": "auto",
            "device": "cpu",
            "compute_type": "int8",
        },
        "tts": {
            "backend": "kokoro",
            "voice": "hf_alpha",
            "speed": 1.0,
            "volume": 1.0,
        },
        "wake": {
            "enabled": False,
            "cooldown_seconds": 1.0,
            "start_timeout_seconds": 5.0,
            "end_silence_seconds": 1.2,
            "max_command_seconds": 20.0,
            "return_to_standby": True,
            "speak_reply": True,
            "phrases": {},
        },
    },
    "conversation": {
        "models": ["gemma-4-e4b"],
        "own_server": None,
        "context_tokens": 4096,
        "max_reply_tokens": 320,
        "temperature": 0.7,
        "first_wait_seconds": 60,
        "next_wait_seconds": 20,
        "session_idle_minutes": 30,
        "keep_loaded_minutes": 5,
        "use_memory": True,
        "follow_up_seconds": 8,
        "barge_in": "wake_word",
    },
    "companion": {
        "notice_feelings": True,
        "adapt_answers": True,
        "adapt_voice": True,
        "intensity": "balanced",
        "address": "neutral",
        "custom_mode": None,
        "custom_modes": {},
    },
    "avatar": {
        "enabled": False,
        "character": "samriddhi",
        "size": 360,
        "position": None,
        "always_on_top": True,
        "click_through": False,
        "animation": True,
        "idle_motion": True,
        "lip_sync": True,
        "intensity": "balanced",
        "performance": "auto",
    },
    "pc": {
        "enabled": False,
        "permissions": {area: False for area in AREAS} | {"system": True},
        "confirm": "changes",
        "open_apps": "listed",
        "approval_seconds": 120,
        "folders": [],
        "apps": [],
        "sites": [],
        "workflows": {},
        "phones": {},
        "home": {"address": "", "devices": {}},
    },
}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict merging `override` recursively onto a copy of `base`."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


# Lists in which each entry stands for itself, and the order means nothing.
_SETS = ("pc.folders", "pc.apps", "pc.sites")


def _rebase_entries(old: list[Any], mine: list[Any], latest: list[Any]) -> list[Any]:
    """Add and remove only what `mine` did, so that nobody brings back what another took away."""

    def name(entry: Any) -> str:
        return str(entry.get("path") if isinstance(entry, dict) else entry).casefold()

    added = [entry for entry in mine if entry not in old]
    gone = {name(entry) for entry in (*old, *added) if entry not in mine or entry in added}
    return copy.deepcopy([entry for entry in latest if name(entry) not in gone] + added)


def rebase(old: Any, mine: Any, latest: Any, path: str = "") -> Any:
    """Put what changed from `old` to `mine` on top of `latest`, and leave the rest of it alone."""
    if path in _SETS and all(isinstance(value, list) for value in (old, mine, latest)):
        return _rebase_entries(old, mine, latest)
    if not (isinstance(old, dict) and isinstance(mine, dict) and isinstance(latest, dict)):
        return copy.deepcopy(latest if mine == old else mine)
    result = copy.deepcopy(latest)
    for key in {*old, *mine}:
        if key not in mine:
            result.pop(key, None)
        elif key not in old or key not in latest:
            if key not in old or mine[key] != old[key]:
                result[key] = copy.deepcopy(mine[key])
        else:
            inner = f"{path}.{key}" if path else str(key)
            result[key] = rebase(old[key], mine[key], latest[key], inner)
    return result


def _scan_forbidden_keys(data: Any, path: str = "") -> list[str]:
    violations: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            key_str = str(key)
            key_lower = key_str.lower()
            full_path = f"{path}.{key_str}" if path else key_str
            if key_lower in _FORBIDDEN_KEY_NAMES or any(
                frag in key_lower
                for frag in ("api_key", "private_key", "secret_key", "access_token")
            ):
                violations.append(f"Secret-like key '{full_path}' is forbidden in config/.")
            violations.extend(_scan_forbidden_keys(value, full_path))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            violations.extend(_scan_forbidden_keys(item, f"{path}[{idx}]"))
    return violations


def _is_number(value: Any, low: float, high: float) -> bool:
    return (
        not isinstance(value, bool) and isinstance(value, (int, float)) and low <= value <= high
    )


def _validate_wake(wake: Any) -> list[str]:
    """Check types and ranges. Whether a phrase can work is decided when it is used."""
    if not isinstance(wake, dict):
        return ["voice.wake must be an object."]
    errors = [
        f"voice.wake.{key} must be a boolean."
        for key in ("enabled", "return_to_standby", "speak_reply")
        if not isinstance(wake.get(key, False), bool)
    ]
    for key, (low, high) in _WAKE_RANGES.items():
        if key in wake and not _is_number(wake[key], low, high):
            errors.append(f"voice.wake.{key} must be between {low} and {high}.")
    phrases = wake.get("phrases", {})
    if not isinstance(phrases, dict) or len(phrases) > 50:
        return [*errors, "voice.wake.phrases must be an object with at most 50 phrases."]
    for phrase_id, item in phrases.items():
        where = f"voice.wake.phrases.{str(phrase_id)[:40]}"
        if not isinstance(phrase_id, str) or not _WAKE_ID_RE.match(phrase_id):
            errors.append(f"{where}: the name must be lower-case letters, digits, underscores.")
        if not isinstance(item, dict) or set(item) - _WAKE_PHRASE_KEYS:
            errors.append(f"{where} may only contain {sorted(_WAKE_PHRASE_KEYS)}.")
            continue
        if not isinstance(item.get("enabled", False), bool):
            errors.append(f"{where}.enabled must be a boolean.")
        if not _is_number(item.get("threshold", 0.1), 0.01, 0.95):
            errors.append(f"{where}.threshold must be between 0.01 and 0.95.")
        if not _is_number(item.get("boost", 1.5), 0.5, 5):
            errors.append(f"{where}.boost must be between 0.5 and 5.")
        for key in ("text", "language", "model"):
            if key in item and not _is_plain_text(item[key]):
                errors.append(f"{where}.{key} must be text of 1 to 80 characters.")
        sounds = item.get("sounds", ["x"])
        if not (
            isinstance(sounds, list)
            and 1 <= len(sounds) <= 10
            and all(_is_plain_text(s, 200) for s in sounds)
        ):
            errors.append(f"{where}.sounds must be a list of 1 to 10 pronunciations.")
    return errors


def _is_plain_text(value: Any, limit: int = 80) -> bool:
    """One line of visible text."""
    return isinstance(value, str) and 0 < len(value.strip()) <= limit and value.isprintable()


def _validate_voice(voice: Any) -> list[str]:
    """Validate the optional `voice` section; every key may be left out."""
    if not isinstance(voice, dict):
        return ["voice section must be an object."]
    errors: list[str] = []
    for key in ("input_device", "output_device"):
        name = voice.get(key)
        if name is not None and (not isinstance(name, str) or not name.strip()):
            errors.append(f"voice.{key} must be null or a device name.")
    rate = voice.get("sample_rate", 16000)
    if not isinstance(rate, int) or not _is_number(rate, 8000, 48000):
        errors.append("voice.sample_rate must be an integer between 8000 and 48000.")
    if not _is_number(voice.get("max_record_seconds", 60), 1, 300):
        errors.append("voice.max_record_seconds must be between 1 and 300.")
    if not isinstance(voice.get("press_enter_to_record", True), bool):
        errors.append("voice.press_enter_to_record must be a boolean.")

    choices = {
        "stt": {
            "backend": ALLOWED_STT_BACKENDS,
            "language": ALLOWED_STT_LANGUAGES,
            "device": ALLOWED_STT_DEVICES,
            "compute_type": ALLOWED_STT_COMPUTE_TYPES,
        },
        "tts": {"backend": ALLOWED_TTS_BACKENDS},
    }
    for section, name_key in (("stt", "model"), ("tts", "voice")):
        cfg = voice.get(section, {})
        if not isinstance(cfg, dict):
            errors.append(f"voice.{section} must be an object.")
            continue
        for key, allowed in choices[section].items():
            if key in cfg and (not isinstance(cfg[key], str) or cfg[key] not in allowed):
                errors.append(f"voice.{section}.{key} must be one of {sorted(allowed)}.")
        name = cfg.get(name_key)
        if name_key in cfg and (not isinstance(name, str) or not _VOICE_NAME_RE.match(name)):
            errors.append(f"voice.{section}.{name_key} must be a plain name without a path.")
        if section == "tts" and not _is_number(cfg.get("speed", 1.0), 0.5, 2.0):
            errors.append("voice.tts.speed must be between 0.5 and 2.0.")
        if section == "tts" and not _is_number(cfg.get("volume", 1.0), 0.0, 1.0):
            errors.append("voice.tts.volume must be between 0.0 and 1.0.")
    return errors + _validate_wake(voice.get("wake", {}))


def _validate_conversation(cfg: Any) -> list[str]:
    """Validate the optional `conversation` section; every key may be left out."""
    if not isinstance(cfg, dict):
        return ["conversation section must be an object."]
    errors: list[str] = []
    for key, (low, high) in _CONVERSATION_RANGES.items():
        if key in cfg and not _is_number(cfg[key], low, high):
            errors.append(f"conversation.{key} must be between {low} and {high}.")
    for key in ("context_tokens", "max_reply_tokens"):
        if key in cfg and not isinstance(cfg[key], int):
            errors.append(f"conversation.{key} must be a whole number.")
    if not errors and cfg.get("max_reply_tokens", 320) * 2 > cfg.get("context_tokens", 4096):
        errors.append("conversation.max_reply_tokens may use at most half of context_tokens.")
    names = cfg.get("models", [])
    if not isinstance(names, list) or not all(
        isinstance(n, str) and _VOICE_NAME_RE.match(n) for n in names
    ):
        errors.append("conversation.models must be a list of plain names without a path.")
    server = cfg.get("own_server")
    if server is not None:
        address = (
            _LOOPBACK_URL_RE.match(server["url"])
            if isinstance(server, dict)
            and set(server) == {"url", "model"}
            and isinstance(server["url"], str)
            and _is_plain_text(server["model"])
            else None
        )
        if address is None or not 1 <= int(address[1]) <= 65_535:
            errors.append(
                "conversation.own_server must be null or have a 'model' and a 'url' on this "
                "computer, such as http://127.0.0.1:11434."
            )
        elif _CLOUD_MODEL_RE.search(server["model"]):
            errors.append("conversation.own_server must not use a cloud model.")
    if not isinstance(cfg.get("use_memory", True), bool):
        errors.append("conversation.use_memory must be a boolean.")
    barge_in = cfg.get("barge_in", "off")
    if not isinstance(barge_in, str) or barge_in not in ALLOWED_BARGE_IN:
        errors.append(f"conversation.barge_in must be one of {sorted(ALLOWED_BARGE_IN)}.")
    return errors


def _validate_companion(cfg: Any) -> list[str]:
    """Validate the optional `companion` section. It can change SAM's tone, not who she is."""
    if not isinstance(cfg, dict):
        return ["companion section must be an object."]
    errors: list[str] = []
    known = {*COMPANION_SWITCHES, *COMPANION_CHOICES, "custom_mode", "custom_modes"}
    if set(cfg) - known:
        errors.append(
            f"companion may only contain {sorted(known)}. "
            "Core identity cannot be overridden via config."
        )
    for key in COMPANION_SWITCHES:
        if not isinstance(cfg.get(key, True), bool):
            errors.append(f"companion.{key} must be a boolean.")
    for key, allowed in COMPANION_CHOICES.items():
        if key in cfg and cfg[key] not in allowed:
            errors.append(f"companion.{key} must be one of {list(allowed)}.")
    modes = cfg.get("custom_modes", {})
    errors += custom_mode_errors(modes)
    chosen = cfg.get("custom_mode")
    if chosen is not None and not (
        isinstance(chosen, str) and isinstance(modes, dict) and chosen in modes
    ):
        errors.append("companion.custom_mode must be null or the name of a custom mode.")
    return errors


def _validate_avatar(cfg: Any) -> list[str]:
    """Validate the optional `avatar` section. It names a character, never a file."""
    if not isinstance(cfg, dict):
        return ["avatar section must be an object."]
    errors: list[str] = []
    known = {*AVATAR_SWITCHES, *AVATAR_CHOICES, "character", "size", "position"}
    if set(cfg) - known:
        errors.append(f"avatar may only contain {sorted(known)}.")
    for key in AVATAR_SWITCHES:
        if not isinstance(cfg.get(key, True), bool):
            errors.append(f"avatar.{key} must be a boolean.")
    for key, allowed in AVATAR_CHOICES.items():
        if key in cfg and cfg[key] not in allowed:
            errors.append(f"avatar.{key} must be one of {list(allowed)}.")
    name = cfg.get("character", "samriddhi")
    if not isinstance(name, str) or not CHARACTER_NAME_RE.match(name):
        errors.append("avatar.character must be a name of lower-case letters, digits, and '_'.")
    size = cfg.get("size", 360)
    if not isinstance(size, int) or not _is_number(size, *AVATAR_SIZES):
        errors.append(f"avatar.size must be {AVATAR_SIZES[0]} to {AVATAR_SIZES[1]}.")
    position = cfg.get("position")
    if position is not None and not (
        isinstance(position, list)
        and len(position) == 2
        and all(isinstance(v, int) and _is_number(v, -100_000, 100_000) for v in position)
    ):
        errors.append("avatar.position must be null or two whole numbers.")
    return errors


def _validate_desktop(cfg: Any) -> list[str]:
    """Validate the optional `desktop` section: how the window behaves."""
    if not isinstance(cfg, dict):
        return ["desktop section must be an object."]
    errors = [
        f"desktop.{key} must be a boolean."
        for key in DESKTOP_SWITCHES
        if not isinstance(cfg.get(key, False), bool)
    ]
    if set(cfg) - {*DESKTOP_SWITCHES, "theme"}:
        errors.append(f"desktop may only contain {sorted((*DESKTOP_SWITCHES, 'theme'))}.")
    if cfg.get("theme", "auto") not in DESKTOP_THEMES:
        errors.append(f"desktop.theme must be one of {list(DESKTOP_THEMES)}.")
    return errors


_PHONE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{3,79}\Z")
_DEVICE_RE = re.compile(r"(?:light|switch|sensor|binary_sensor|scene)\.[a-z0-9_]{1,120}\Z")


def _validate_pc(cfg: Any) -> list[str]:
    """Validate the optional `pc` section: what SAM may do on this computer."""
    if not isinstance(cfg, dict):
        return ["pc section must be an object."]
    errors: list[str] = []
    known = {"enabled", "permissions", "confirm", "approval_seconds", "folders", "apps", "sites",
             "workflows", "open_apps", "phones", "home"}  # fmt: skip
    if set(cfg) - known:
        errors.append(f"pc may only contain {sorted(known)}.")
    if not isinstance(cfg.get("enabled", False), bool):
        errors.append("pc.enabled must be a boolean.")
    permissions = cfg.get("permissions", {})
    if not isinstance(permissions, dict) or not all(
        name in AREAS and isinstance(on, bool) for name, on in permissions.items()
    ):
        errors.append(f"pc.permissions must have booleans for {list(AREAS)}.")
    if cfg.get("confirm", "changes") not in CONFIRM:
        errors.append(f"pc.confirm must be one of {list(CONFIRM)}.")
    if cfg.get("open_apps", "listed") not in OPEN_APPS:
        errors.append(f"pc.open_apps must be one of {list(OPEN_APPS)}.")
    if not _is_number(cfg.get("approval_seconds", 120), 10, 600):
        errors.append("pc.approval_seconds must be between 10 and 600.")
    folders = cfg.get("folders", [])
    if not isinstance(folders, list) or not all(
        isinstance(item, dict)
        and set(item) == {"path", "access"}
        and _is_plain_text(item["path"], 400)
        and re.match(r"[A-Za-z]:\\.", item["path"])
        and item["access"] in ACCESS
        for item in folders
    ):
        errors.append(f"pc.folders must be a list of a full 'path' and an 'access' of {ACCESS}.")
    apps = cfg.get("apps", [])
    if not isinstance(apps, list) or not all(_is_plain_text(name, 100) for name in apps):
        errors.append("pc.apps must be a list of app names.")
    sites = cfg.get("sites", [])
    if not isinstance(sites, list) or not all(
        isinstance(site, str) and SITE_RE.match(site) for site in sites
    ):
        errors.append("pc.sites must be a list of website names such as wikipedia.org.")
    phones = cfg.get("phones", {})
    if not isinstance(phones, dict) or not all(
        _PHONE_RE.match(serial) and _is_plain_text(name, 60) for serial, name in phones.items()
    ):
        errors.append("pc.phones must give each serial number a name.")
    home = cfg.get("home", {})
    devices = home.get("devices", {}) if isinstance(home, dict) else None
    if (
        not isinstance(home, dict)
        or set(home) - {"address", "devices"}
        or not isinstance(home.get("address", ""), str)
        or not re.match(r"(?:https?://[A-Za-z0-9.:\[\]-]{1,200})?\Z", home.get("address", ""))
        or not isinstance(devices, dict)
        or not all(_DEVICE_RE.match(d) and _is_plain_text(n, 80) for d, n in devices.items())
    ):
        errors.append("pc.home must have an 'address' and 'devices' such as light.kitchen.")
    return errors + _validate_workflows(cfg.get("workflows", {}))


def _validate_workflows(workflows: Any) -> list[str]:
    if not isinstance(workflows, dict) or len(workflows) > 50:
        return ["pc.workflows must be an object with at most 50 workflows."]
    errors = []
    for name, item in workflows.items():
        steps = item.get("steps") if isinstance(item, dict) else None
        if (
            not re.match(r"[^\W_][\w -]{0,40}\Z", name)
            or name != name.casefold()
            or not isinstance(item, dict)
            or set(item) - {"about", "steps"}
            or not isinstance(item.get("about", ""), str)
            or not isinstance(steps, list)
            or not 1 <= len(steps) <= 12
            or not all(_is_step(step) for step in steps)
        ):
            errors.append(
                f"pc.workflows.{name[:40]} needs a lower-case name and 1 to 12 'steps', each "
                "with an 'action' and text 'params'."
            )
    return errors


def _browser_allowed(pc: Any) -> bool:
    permissions = pc.get("permissions") if isinstance(pc, dict) else None
    return isinstance(permissions, dict) and permissions.get("browser") is True


def _is_step(step: Any) -> bool:
    return (
        isinstance(step, dict)
        and not set(step) - {"action", "params"}
        and isinstance(step.get("action"), str)
        and isinstance(step.get("params", {}), dict)
        and all(isinstance(value, str) for value in step.get("params", {}).values())
    )


def validate_config(data: Any) -> list[str]:
    """Validate a SAM configuration mapping and return a list of error messages."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Configuration root must be a JSON object."]

    errors.extend(_scan_forbidden_keys(data))

    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}.")
    if "desktop" in data:
        errors.extend(_validate_desktop(data["desktop"]))

    modes = data.get("modes")
    if not isinstance(modes, dict):
        errors.append("modes section must be an object.")
    else:
        if modes.get("personality_mode") not in ALLOWED_PERSONALITY_MODES:
            errors.append(
                f"modes.personality_mode must be one of {sorted(ALLOWED_PERSONALITY_MODES)}."
            )
        if modes.get("resource_mode") not in ALLOWED_RESOURCE_MODES:
            errors.append(f"modes.resource_mode must be one of {sorted(ALLOWED_RESOURCE_MODES)}.")
        if modes.get("network_mode") not in ALLOWED_NETWORK_MODES:
            errors.append(f"modes.network_mode must be one of {sorted(ALLOWED_NETWORK_MODES)}.")
        elif modes.get("network_mode") != "offline" and not _browser_allowed(data.get("pc")):
            errors.append(
                "modes.network_mode can only be 'online_approved' while the pc permission "
                "'browser' is on."
            )

    personality = data.get("personality")
    if not isinstance(personality, dict):
        errors.append("personality section must be an object.")
    else:
        allowed_personality_keys = {
            "language_mix",
            "warmth",
            "playfulness",
            "response_length",
            "quiet_hours",
        }
        extra_keys = set(personality.keys()) - allowed_personality_keys
        if extra_keys:
            errors.append(
                f"personality contains disallowed keys: {sorted(extra_keys)}. "
                "Core identity cannot be overridden via config."
            )
        if personality.get("language_mix") not in ALLOWED_LANGUAGE_MIX:
            errors.append(
                f"personality.language_mix must be one of {sorted(ALLOWED_LANGUAGE_MIX)}."
            )
        if personality.get("warmth") not in ALLOWED_WARMTH:
            errors.append(f"personality.warmth must be one of {sorted(ALLOWED_WARMTH)}.")
        if personality.get("playfulness") not in ALLOWED_PLAYFULNESS:
            errors.append(
                f"personality.playfulness must be one of {sorted(ALLOWED_PLAYFULNESS)}."
            )
        if personality.get("response_length") not in ALLOWED_RESPONSE_LENGTH:
            errors.append(
                f"personality.response_length must be one of {sorted(ALLOWED_RESPONSE_LENGTH)}."
            )
        quiet = personality.get("quiet_hours")
        if not isinstance(quiet, dict):
            errors.append("personality.quiet_hours must be an object.")
        else:
            if not isinstance(quiet.get("enabled"), bool):
                errors.append("personality.quiet_hours.enabled must be a boolean.")
            for field in ("start", "end"):
                val = quiet.get(field)
                if not isinstance(val, str) or not _TIME_HHMM_RE.match(val):
                    errors.append(f"personality.quiet_hours.{field} must use HH:MM (24-hour).")

    logging_cfg = data.get("logging")
    if not isinstance(logging_cfg, dict):
        errors.append("logging section must be an object.")
    else:
        if logging_cfg.get("level") not in ALLOWED_LOG_LEVELS:
            errors.append(f"logging.level must be one of {sorted(ALLOWED_LOG_LEVELS)}.")
        max_bytes = logging_cfg.get("max_bytes")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1024:
            errors.append("logging.max_bytes must be an integer >= 1024.")
        backup_count = logging_cfg.get("backup_count")
        if (
            isinstance(backup_count, bool)
            or not isinstance(backup_count, int)
            or not (1 <= backup_count <= 20)
        ):
            errors.append("logging.backup_count must be an integer between 1 and 20.")
        if logging_cfg.get("redact_sensitive") is not True:
            errors.append("logging.redact_sensitive must remain true in V1.")

    resources = data.get("resources")
    if not isinstance(resources, dict):
        errors.append("resources section must be an object.")
    else:
        low_ram = resources.get("low_ram_free_mb")
        if isinstance(low_ram, bool) or not isinstance(low_ram, int) or low_ram < 256:
            errors.append("resources.low_ram_free_mb must be an integer >= 256.")
        if not isinstance(resources.get("eco_on_battery"), bool):
            errors.append("resources.eco_on_battery must be a boolean.")
        if not isinstance(resources.get("lazy_gpu_checks"), bool):
            errors.append("resources.lazy_gpu_checks must be a boolean.")

    modules = data.get("modules")
    if not isinstance(modules, dict):
        errors.append("modules section must be an object.")
    else:
        for mod_id, mod_cfg in modules.items():
            if not isinstance(mod_cfg, dict) or not isinstance(mod_cfg.get("enabled"), bool):
                errors.append(f"modules.{mod_id}.enabled must be a boolean.")

    # Optional in V1/V2 configs for backward compatibility.
    memory_cfg = data.get("memory")
    if memory_cfg is not None:
        if not isinstance(memory_cfg, dict):
            errors.append("memory section must be an object.")
        else:
            for flag in ("required", "incognito", "allow_short_term_persistence"):
                if flag in memory_cfg and not isinstance(memory_cfg.get(flag), bool):
                    errors.append(f"memory.{flag} must be a boolean.")
            vec_dim = memory_cfg.get("vector_dim")
            if vec_dim is not None and (
                isinstance(vec_dim, bool)
                or not isinstance(vec_dim, int)
                or not (16 <= vec_dim <= 4096)
            ):
                errors.append("memory.vector_dim must be an integer between 16 and 4096.")
            retention = memory_cfg.get("backup_retention")
            if retention is not None and (
                isinstance(retention, bool)
                or not isinstance(retention, int)
                or not (1 <= retention <= 100)
            ):
                errors.append("memory.backup_retention must be an integer between 1 and 100.")

    # Optional, so V1-V3 configs stay valid.
    if "voice" in data:
        errors.extend(_validate_voice(data["voice"]))
    if "conversation" in data:
        errors.extend(_validate_conversation(data["conversation"]))
    if "companion" in data:
        errors.extend(_validate_companion(data["companion"]))

    if "avatar" in data:
        errors.extend(_validate_avatar(data["avatar"]))
    if "pc" in data:
        errors.extend(_validate_pc(data["pc"]))

    return errors


def atomic_write_json(
    target: Path,
    payload: dict[str, Any],
    *,
    retries: int = 3,
    retry_delay_s: float = 0.05,
) -> None:
    """Write JSON atomically on Windows via temp file + fsync + os.replace()."""
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.stem}_",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())

        last_err: OSError | None = None
        for attempt in range(max(1, retries)):
            try:
                os.replace(tmp_path, target)
                return
            except PermissionError as exc:
                last_err = exc
                if attempt + 1 < retries:
                    time.sleep(retry_delay_s)
        if last_err is not None:
            raise last_err
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def read_config_json(path: Path) -> Any:
    """Parse JSON config, accepting the BOM-marked encodings Windows editors and shells write."""
    raw = path.read_bytes()
    is_utf16 = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return json.loads(raw.decode("utf-16" if is_utf16 else "utf-8-sig"))


# Each function turns settings of that schema version into the next one. V1 to V11 only added
# settings, which the defaults fill in, so there has been no need for one yet.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


def migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Bring older settings up to the schema version of this SAM. The file is not touched."""
    version = raw.get("schema_version", SCHEMA_VERSION)
    if type(version) is int and version > SCHEMA_VERSION:
        raise ConfigError(
            "These settings were saved by a newer SAM. Update SAM, or go back to an earlier "
            "copy from the backups folder."
        )
    while type(version) is int and version < SCHEMA_VERSION and version in MIGRATIONS:
        raw = MIGRATIONS[version](copy.deepcopy(raw)) | {"schema_version": version + 1}
        version += 1
    return raw


def _recovered_defaults(defaults: dict[str, Any], raw: Any = None) -> dict[str, Any]:
    """Return safe defaults that never silently undo a private choice.

    A readable boolean `memory.incognito` is kept even when other values are invalid.
    If the user's choice cannot be determined, incognito is forced on (fail private).
    Memory use in conversations, reactions to feelings, and modules that were turned off
    stay off.
    """
    recovered = copy.deepcopy(defaults)
    memory = raw.get("memory", {}) if isinstance(raw, dict) else None
    if isinstance(memory, dict):
        choice = memory.get("incognito", recovered["memory"]["incognito"])
        incognito = choice if isinstance(choice, bool) else True
    else:
        incognito = True
    recovered["memory"]["incognito"] = incognito
    if isinstance(raw, dict):
        talk = raw.get("conversation", {})
        use = talk.get("use_memory", True) if isinstance(talk, dict) else False
        recovered["conversation"]["use_memory"] = use is True
        feelings = raw.get("companion", {})
        for key in COMPANION_SWITCHES:
            on = feelings.get(key, True) if isinstance(feelings, dict) else False
            recovered["companion"][key] = on is True
        modules = raw.get("modules", {})
        for name, default in recovered["modules"].items():
            module = modules.get(name, default) if isinstance(modules, dict) else default
            if isinstance(module, dict) and module.get("enabled") is False:
                default["enabled"] = False
    return recovered


_INCOGNITO_FORCED_NOTE = (
    " Incognito is on until the config is fixed or reset with 'sam config --reset'."
)


@dataclass(slots=True)
class ConfigLoadResult:
    """Result of loading configuration with recovery diagnostics."""

    config: dict[str, Any]
    source: str
    recovered: bool = False
    warnings: list[str] | None = None


class ConfigManager:
    """Manages safe loading, validation, backup-before-write, and atomic updates."""

    def __init__(
        self,
        local_config_path: Path,
        *,
        default_config_path: Path | None = None,
        backups_dir: Path | None = None,
    ) -> None:
        self.local_config_path = local_config_path
        self.default_config_path = default_config_path
        self.backups_dir = backups_dir or (local_config_path.parent.parent / "backups" / "config")

    def _base_defaults(self) -> dict[str, Any]:
        if self.default_config_path is not None and self.default_config_path.exists():
            try:
                raw = read_config_json(self.default_config_path)
                if isinstance(raw, dict) and not validate_config(raw):
                    # An update brings new settings, but never changes this file.
                    return deep_merge(DEFAULT_CONFIG, raw)
            except (OSError, ValueError):
                pass
        return copy.deepcopy(DEFAULT_CONFIG)

    def load(self, *, recover: bool = True) -> ConfigLoadResult:
        """Load local configuration; optionally recover cleanly to safe defaults."""
        defaults = self._base_defaults()
        warnings: list[str] = []

        if not self.local_config_path.exists():
            return ConfigLoadResult(
                config=defaults,
                source="defaults (local_config.json not created yet)",
                recovered=False,
                warnings=warnings,
            )

        try:
            raw = read_config_json(self.local_config_path)
        except (OSError, ValueError) as exc:  # ValueError covers bad JSON and bad encoding
            if not recover:
                raise ConfigError(f"Failed to read configuration: {exc}") from exc
            warnings.append(
                f"Corrupted or unreadable config ({exc}); recovered safe defaults."
                + _INCOGNITO_FORCED_NOTE
            )
            return ConfigLoadResult(
                config=_recovered_defaults(defaults),
                source="defaults (recovered from corrupt local_config.json)",
                recovered=True,
                warnings=warnings,
            )

        if not isinstance(raw, dict):
            if not recover:
                raise ConfigError("Configuration root must be a JSON object.")
            warnings.append(
                "Invalid config root type; recovered safe defaults." + _INCOGNITO_FORCED_NOTE
            )
            return ConfigLoadResult(
                config=_recovered_defaults(defaults),
                source="defaults (recovered from invalid root)",
                recovered=True,
                warnings=warnings,
            )

        try:
            merged = deep_merge(defaults, migrate(raw))
            errors = validate_config(merged)
        except ConfigError as exc:
            merged, errors = defaults, [str(exc)]
        if errors:
            if not recover:
                raise ConfigError("Configuration validation failed: " + "; ".join(errors))
            warnings.append(
                "Invalid config values detected; recovered safe defaults: " + "; ".join(errors)
            )
            recovered = _recovered_defaults(defaults, raw)
            if recovered["memory"]["incognito"]:
                warnings[-1] += _INCOGNITO_FORCED_NOTE
            return ConfigLoadResult(
                config=recovered,
                source="defaults (recovered from invalid values)",
                recovered=True,
                warnings=warnings,
            )

        return ConfigLoadResult(
            config=merged,
            source=str(self.local_config_path),
            recovered=False,
            warnings=warnings,
        )

    def backup_existing(self) -> Path | None:
        """Save a timestamped backup copy of `local_config.json` if it exists."""
        if not self.local_config_path.exists():
            return None
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        while True:
            stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S_%fZ")
            backup_path = self.backups_dir / f"local_config.{stamp}.json.bak"
            try:
                backup_path.open("xb").close()
                break
            except FileExistsError:  # Saved twice in one moment: no copy may replace another.
                time.sleep(0.002)
        shutil.copy2(self.local_config_path, backup_path)
        for old in sorted(self.backups_dir.glob("local_config.*.json.bak"))[:-KEPT_BACKUPS]:
            with suppress(OSError):
                old.unlink()
        return backup_path

    def save(self, config: dict[str, Any]) -> Path | None:
        """Validate, back up existing file, and atomically write configuration."""
        errors = validate_config(config)
        if errors:
            raise ConfigError("Refusing to save invalid configuration: " + "; ".join(errors))
        try:
            backup_path = self.backup_existing()
            atomic_write_json(self.local_config_path, config)
            return backup_path
        except OSError as exc:
            raise ConfigError(f"Failed to write configuration atomically: {exc}") from exc

    def reset_to_defaults(self) -> tuple[dict[str, Any], Path | None]:
        """Back up existing local config and atomically write validated safe defaults."""
        defaults = self._base_defaults()
        backup_path = self.save(defaults)
        return defaults, backup_path
