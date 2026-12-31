"""Change, reset, export, import, and restore settings safely.

Every write reads the newest file first, under a lock, so that two SAM windows never undo each
other. It is checked as a whole, backed up, and written in one step. Anything that would let SAM
do or hear more than before needs a yes for exactly that change; a file can never give one.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from sam import APP_NAME, ROADMAP_VERSION, __version__
from sam.core.config import (
    DEFAULT_CONFIG,
    ConfigManager,
    atomic_write_json,
    deep_merge,
    read_config_json,
    validate_config,
)
from sam.core.errors import ConfigError
from sam.memory.errors import MemoryBusyError
from sam.memory.manager import AdvisoryFileLock
from sam.pc_control.policy import ACCESS, AREAS
from sam.settings.catalog import BY_PATH

EXPORT_FORMAT = 1
_MAX_FILE_BYTES = 1_000_000
# What a file from elsewhere may never set: permissions, privacy, and this computer's devices.
NEVER_IMPORTED = (
    "app", "schema_version", "logging", "pc", "memory", "modes.network_mode",
    "conversation.own_server", "conversation.use_memory", "voice.wake.enabled",
    "voice.input_device", "voice.output_device", "desktop.listen_on_start", "modules",
)  # fmt: skip
_MISSING = object()
_VERBS = {"read": "read", "write": "read and change", "run": "change and run"}


class NeedsYesError(ConfigError):
    """The change gives SAM more access than before. `reasons` says exactly what."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("This needs your yes: " + "; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True, slots=True)
class Change:
    config: dict[str, Any] = field(repr=False)
    changed: tuple[str, ...]
    backup: Path | None = None
    left_out: tuple[str, ...] = ()  # Parts of an imported file that were not used.


def get(config: Mapping[str, Any], path: str, default: Any = None) -> Any:
    value: Any = config
    for key in path.split("."):
        if not isinstance(value, Mapping) or key not in value:
            return default
        value = value[key]
    return value


def _put(config: dict[str, Any], path: str, value: Any) -> None:
    *above, last = path.split(".")
    for key in above:
        config = config.setdefault(key, {})
        if not isinstance(config, dict):
            raise ConfigError(f"There is no setting '{path}'.")
    if value is _MISSING:
        config.pop(last, None)
    else:
        config[last] = copy.deepcopy(value)


def _leaves(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _leaves(item, f"{path}.{key}" if path else str(key))
    else:
        yield path, value


def differences(old: Mapping[str, Any], new: Mapping[str, Any]) -> tuple[str, ...]:
    before, after = dict(_leaves(old)), dict(_leaves(new))
    return tuple(
        sorted(k for k in {*before, *after} if before.get(k, _MISSING) != after.get(k, _MISSING))
    )


def _rule_for(folders: Iterable[Mapping[str, str]], path: str) -> str | None:
    """The access that counts for `path`: that of the innermost folder around it."""
    place = PureWindowsPath(path.casefold())
    around = [
        (len(folder.parts), item["access"])
        for item in folders
        if (folder := PureWindowsPath(item["path"].casefold())) in (place, *place.parents)
    ]
    return max(around)[1] if around else None


def allowed_again(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """What comes back when a feature that was off is switched on with its old permissions."""

    def back(module: str) -> bool:
        path = f"modules.{module}.enabled"
        return get(old, path, True) is False and get(new, path, True) is not False

    found = []
    if back("pc_control") and get(new, "pc.enabled") is True:
        may = [text for area, text in AREAS.items() if get(new, f"pc.permissions.{area}") is True]
        may += [f"use {item['path']}" for item in get(new, "pc.folders", [])]
        found.append(f"PC control works again, so SAM may {'; '.join(may) or 'be asked for more'}")
    incognito = get(new, "memory.incognito") is True
    if back("memory") and get(new, "conversation.use_memory", True) and not incognito:
        found.append("SAM reads your saved notes in conversations again")
    if back("voice") and get(new, "voice.wake.enabled") is True:
        found.append("SAM may keep the microphone on to wait for her name")
    return found


def widened(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Say in plain words what SAM may do, hear, or keep in `new` but not in `old`."""
    found: list[str] = []

    def turned_on(path: str) -> bool:
        return get(new, path) is True and get(old, path) is not True

    for path, text in (
        ("pc.enabled", "SAM may use the PC permissions that are switched on"),
        ("desktop.listen_on_start", "the microphone turns on by itself when SAM opens"),
        ("voice.wake.enabled", "SAM may keep the microphone on to wait for her name"),
        ("memory.allow_short_term_persistence", "SAM may save short notes for a day"),
        ("conversation.use_memory", "SAM reads your saved notes in conversations"),
    ):
        if turned_on(path):
            found.append(text)
    if get(old, "memory.incognito") is True and get(new, "memory.incognito") is not True:
        found.append("incognito ends, so SAM may read and write her memory")
    for area, text in AREAS.items():
        if turned_on(f"pc.permissions.{area}"):
            found.append(f"SAM may {text}")
    if get(old, "pc.confirm") == "everything" and get(new, "pc.confirm") != "everything":
        found.append("SAM no longer asks before she only looks at something")
    if get(new, "pc.open_apps") == "any" and get(old, "pc.open_apps") != "any":
        found.append("SAM opens any installed app at once, for anybody she hears")
    if get(new, "pc.approval_seconds", 0) > get(old, "pc.approval_seconds", 0):
        found.append("your yes stays valid for longer")
    had = {item["path"].casefold(): item["access"] for item in get(old, "pc.folders", [])}
    for item in get(new, "pc.folders", []):
        before = had.get(item["path"].casefold())
        if before is None or ACCESS.index(item["access"]) > ACCESS.index(before):
            found.append(f"SAM may {_VERBS[item['access']]} files in {item['path']}")
    # Without its own rule, a folder follows the one around it, which may allow more.
    named = {item["path"].casefold() for item in get(new, "pc.folders", [])}
    for item in get(old, "pc.folders", []):
        if item["path"].casefold() in named:
            continue
        now = _rule_for(get(new, "pc.folders", []), item["path"])
        if now is not None and ACCESS.index(now) > ACCESS.index(item["access"]):
            found.append(f"SAM may {_VERBS[now]} files in {item['path']}")
    for key, text in (("apps", "SAM may use the app {}"), ("sites", "SAM may open {}")):
        known = {name.casefold() for name in get(old, f"pc.{key}", [])}
        found += [text.format(n) for n in get(new, f"pc.{key}", []) if n.casefold() not in known]
    phones, devices = get(old, "pc.phones", {}), get(old, "pc.home.devices", {})
    found += [f"SAM may use the phone {name}" for serial, name in get(new, "pc.phones", {}).items()
              if serial not in phones]  # fmt: skip
    found += [
        f"SAM may use the device {name}"
        for device, name in get(new, "pc.home.devices", {}).items()
        if device not in devices
    ]
    address = get(new, "pc.home.address", "")
    if address and address != get(old, "pc.home.address", ""):
        found.append(f"SAM may connect to the smart home at {address}")
    server = get(new, "conversation.own_server")
    if server and server != get(old, "conversation.own_server"):
        found.append(f"your conversations go to the program at {server['url']}")
    return list(dict.fromkeys([*found, *allowed_again(old, new)]))


def _with_network(config: dict[str, Any]) -> None:
    """The network mode follows the browser permission; nobody sets it directly."""
    online = get(config, "pc.enabled") is True and get(config, "pc.permissions.browser") is True
    _put(config, "modes.network_mode", "online_approved" if online else "offline")


class SettingsEngine:
    """The only way the window changes settings."""

    def __init__(self, manager: ConfigManager, lock_path: Path) -> None:
        self._manager = manager
        self._lock_path = lock_path

    @contextmanager
    def _alone(self) -> Iterator[None]:
        lock = AdvisoryFileLock(self._lock_path, timeout_s=3.0)
        try:
            lock.acquire()
        except (MemoryBusyError, OSError):
            raise ConfigError("Another SAM window is saving settings. Please try again.") from None
        try:
            yield
        finally:
            lock.release()

    def load(self) -> dict[str, Any]:
        """The saved settings. Raises if the file is damaged, instead of hiding it."""
        return self._manager.load(recover=False).config

    # Changing

    def change(self, changes: Mapping[str, Any], *, confirmed: Iterable[str] = ()) -> Change:
        """Save new values by path. `confirmed` holds the reasons that the user said yes to."""
        for path, value in changes.items():
            known = BY_PATH.get(path)
            if known is not None and (problem := known.problem(value)):
                raise ConfigError(problem)
            if known is None and get(DEFAULT_CONFIG, path, _MISSING) is _MISSING:
                raise ConfigError(f"There is no setting '{path}'.")
        with self._alone():
            updated = copy.deepcopy(self.load())
            for path, value in changes.items():
                _put(updated, path, value)
            return self._save(updated, confirmed)

    def _save(
        self, updated: dict[str, Any], confirmed: Iterable[str], left_out: tuple[str, ...] = ()
    ) -> Change:
        """Compare with the file as it is now, ask if needed, and write. The lock is held."""
        loaded = self._manager.load(recover=True)
        current = loaded.config
        updated = deep_merge(DEFAULT_CONFIG, updated)  # A missing value is judged as what it means.
        _with_network(updated)
        updated["app"] = {
            "name": APP_NAME, "version": __version__, "roadmap_version": ROADMAP_VERSION,
        }  # fmt: skip
        if errors := validate_config(updated):
            raise ConfigError("This cannot be saved: " + " ".join(errors))
        # Exactly these reasons were shown to the user. Anything else is asked again.
        if missing := [r for r in widened(current, updated) if r not in set(confirmed)]:
            raise NeedsYesError(missing)
        changed = differences(current, updated)
        if not loaded.recovered and all(path.startswith("app.") for path in changed):
            return Change(current, (), left_out=left_out)
        return Change(updated, changed, self._manager.save(updated), left_out)

    def reset(self, *paths: str, confirmed: Iterable[str] = ()) -> Change:
        """Set some parts, or everything, back to how SAM comes. Also repairs a damaged file."""
        with self._alone():
            if not paths:
                return self._save(copy.deepcopy(DEFAULT_CONFIG), confirmed)
            updated = copy.deepcopy(self.load())
            for path in paths:
                _put(updated, path, get(DEFAULT_CONFIG, path, _MISSING))
            return self._save(updated, confirmed)

    # Files

    def export(self, target: Path) -> Path:
        """Write the settings that are safe to share. No permission, folder, or device is in it."""
        config = copy.deepcopy(self.load())
        for path in NEVER_IMPORTED:
            _put(config, path, _MISSING)
        content = {"sam_settings": EXPORT_FORMAT, "sam_version": __version__, "settings": config}
        try:
            atomic_write_json(target, content)
        except OSError as exc:
            raise ConfigError(f"The file could not be written ({type(exc).__name__}).") from exc
        return target

    def import_file(self, source: Path, *, confirmed: Iterable[str] = ()) -> Change:
        """Use the settings of an exported file. Permissions in it are ignored, never used."""
        data = _read(source)
        if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
            raise ConfigError("This is not a file with SAM settings.")
        if data.get("sam_settings") != EXPORT_FORMAT:
            raise ConfigError("This file was made by a newer SAM. Please update SAM first.")
        with self._alone():
            updated = copy.deepcopy(self.load())
            left_out = []
            for path, value in _leaves(data["settings"]):
                if value == {}:  # Nothing in it, so nothing of the user's own goes away.
                    continue
                if any(path == p or path.startswith(p + ".") for p in NEVER_IMPORTED):
                    left_out.append(path)
                elif _known(path):
                    _put(updated, path, value)
                else:
                    left_out.append(path)
            return self._save(updated, confirmed, tuple(left_out))

    def backups(self) -> list[tuple[Path, datetime]]:
        """Earlier settings, newest first. One is kept before every change."""
        found = []
        for path in self._manager.backups_dir.glob("local_config.*.json.bak"):
            try:
                made = datetime.strptime(path.name.split(".")[1], "%Y%m%dT%H%M%S_%fZ")
            except ValueError:
                continue
            found.append((path, made.replace(tzinfo=UTC)))
        return sorted(found, key=lambda item: item[1], reverse=True)

    def restore(self, backup: Path, *, confirmed: Iterable[str] = ()) -> Change:
        """Go back to earlier settings. Wider permissions in them need a yes again."""
        if backup not in [path for path, _ in self.backups()]:
            raise ConfigError("That is not one of SAM's own copies of the settings.")
        with self._alone():
            loaded = ConfigManager(backup, default_config_path=self._manager.default_config_path)
            return self._save(loaded.load(recover=False).config, confirmed)


def _known(path: str) -> bool:
    """True for a setting that exists, or something inside one that the user names freely."""
    free = ("companion.custom_modes.", "voice.wake.phrases.")
    return get(DEFAULT_CONFIG, path, _MISSING) is not _MISSING or path.startswith(free)


def _read(source: Path) -> Any:
    try:
        if source.stat().st_size > _MAX_FILE_BYTES:
            raise ConfigError("This file is too big to hold SAM settings.")
        return read_config_json(source)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ConfigError(f"The file could not be read ({type(exc).__name__}).") from None
