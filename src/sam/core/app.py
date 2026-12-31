"""Core application lifecycle, health reporting, and diagnostics for SAM V1."""

from __future__ import annotations

import logging
import os
import platform
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from sam import APP_NAME, ROADMAP_VERSION, __version__
from sam.avatar.avatar import Avatar, settings_from_config
from sam.avatar.character import available_characters
from sam.avatar.errors import AvatarError
from sam.avatar.expressions import AvatarState, expression_for
from sam.companion.modes import all_modes
from sam.conversation.engine import ConversationEngine
from sam.conversation.errors import ConversationError, ModelUnavailableError
from sam.conversation.intents import Quiet, is_unfinished, wants_quiet
from sam.conversation.phrases import say
from sam.conversation.session import Session
from sam.conversation.setup import create_engine, engine_settings, memory_link
from sam.conversation.spoken import SpokenReply
from sam.core.config import (
    AVATAR_CHOICES,
    AVATAR_SWITCHES,
    COMPANION_CHOICES,
    COMPANION_SWITCHES,
    ConfigManager,
    atomic_write_json,
    rebase,
)
from sam.core.errors import (
    ConfigError,
    ModuleRegistryError,
    PersonalityIntegrityError,
    ResourceMonitorError,
    SamError,
)
from sam.core.language import Language
from sam.core.logging_setup import close_logging, configure_logging
from sam.core.modules import BuiltinModule, ModuleRegistry
from sam.core.paths import ProjectPaths
from sam.memory.errors import MemoryBusyError
from sam.memory.manager import AdvisoryFileLock, MemoryManager
from sam.monitoring.resources import ResourceMonitor
from sam.pc_control.policy import Policy, Protected
from sam.personality.loader import PersonalityConstitution, PersonalityLoader
from sam.voice import VoiceManager, create_standby, create_voice_manager
from sam.voice.activation import ActivationState
from sam.voice.errors import VoiceBusyError, VoiceError
from sam.voice.interfaces import MutingAnswer, PausingAnswer, SpokenAnswer, Transcript
from sam.voice.phrases import phrases_from_config
from sam.voice.standby import StandbySession
from sam.voice.wake import SherpaWakeDetector

if TYPE_CHECKING:
    from sam.pc_control.control import PCControl

_GPU_ANSWER_S = 2.0
_NO_ANSWER = {
    "hi": "मैंने सुन लिया, लेकिन मैं अभी जवाब नहीं दे सकती।",
    "en": "I heard you, but I can't answer yet.",
}


class SamApp:
    """Lightweight, local-first SAM V1 application engine."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        personality_loader: PersonalityLoader | None = None,
        resource_monitor: ResourceMonitor | None = None,
    ) -> None:
        self.paths = ProjectPaths.from_root(root)
        self.config_manager = ConfigManager(
            self.paths.local_config_file,
            default_config_path=self.paths.default_config_file,
            backups_dir=self.paths.backups_dir / "config",
        )
        self.personality_loader = personality_loader or PersonalityLoader()
        self._custom_resource_monitor = resource_monitor
        self.resource_monitor: ResourceMonitor | None = None
        self.memory_manager: MemoryManager | None = None
        self._voice_manager: VoiceManager | None = None
        self._standby: StandbySession | None = None
        self._avatar: Avatar | None = None
        self._pc: PCControl | None = None
        # Told what SAM looks at and whether she does it now, next to the line in the terminal.
        self.sight_listener: Callable[[str, bool], None] | None = None
        self._protected: Protected | None = None
        self._config_recovered = False
        self._conversation: ConversationEngine | None = None
        self._voice_session: Session | None = None  # One conversation per run, in RAM only.
        # Replaces the conversation engine if set; receives `(text, source)`.
        self.text_handler: Callable[[str, str], str] | None = None
        self.registry = ModuleRegistry(allowed_base_dir=self.paths.root)
        self.config: dict[str, Any] = {}
        self.config_source: str = "unloaded"
        self.constitution: PersonalityConstitution | None = None
        self.logger: logging.Logger | None = None
        self.safe_mode: bool = False
        self.running: bool = False
        self.startup_warnings: list[str] = []
        self.startup_errors: list[str] = []
        self.startup_ms: float = 0.0
        self._gpu_lock = threading.Lock()
        self._gpu_asked = float("-inf")
        self._gpu_free: float | None = None

    def start(self) -> dict[str, Any]:
        """Start SAM safely, handling failures cleanly without crashing silently."""
        if self.running:
            return self.health()

        t0 = time.perf_counter()
        self.startup_warnings = []
        self.startup_errors = []
        self.safe_mode = False
        self.constitution = None
        self.registry = ModuleRegistry(allowed_base_dir=self.paths.root)

        # 1. Load & validate configuration (with recovery to safe defaults)
        load_result = self.config_manager.load(recover=True)
        self.config = load_result.config
        self.config_source = load_result.source
        self._config_recovered = load_result.recovered
        if load_result.warnings:
            self.startup_warnings.extend(load_result.warnings)

        # 2. Configure privacy-safe rotating logging
        log_cfg = self.config["logging"]
        self.logger, log_warning = configure_logging(
            self.paths.log_file,
            level=str(log_cfg["level"]),
            max_bytes=int(log_cfg["max_bytes"]),
            backup_count=int(log_cfg["backup_count"]),
        )
        if log_warning:
            self.startup_warnings.append(log_warning)

        # 3. Initialize lazy resource monitor
        res_cfg = self.config["resources"]
        self.resource_monitor = self._custom_resource_monitor or ResourceMonitor(
            low_ram_free_mb=int(res_cfg["low_ram_free_mb"]),
            eco_on_battery=bool(res_cfg["eco_on_battery"]),
        )

        # 3b. Construct lazy MemoryManager (zero disk IO, zero DPAPI unlock at startup)
        self.memory_manager = self._create_memory()

        # 3c. Construct voice (opens no microphone or speaker, loads no model)
        self._voice_manager = self._create_voice()

        # 3d. Construct the avatar (opens no window and reads no character)
        self._avatar = self._create_avatar()

        # 4. Load read-only Personality Constitution (fail closed on mismatch!)
        try:
            self.constitution = self.personality_loader.load()
        except PersonalityIntegrityError as exc:
            self.safe_mode = True
            self.startup_errors.append(str(exc))
            self.logger.error("Personality integrity check failed: %s", exc)

        # 4b. Construct the conversation engine (starts and loads no model). Without a verified
        # personality SAM does not talk at all.
        self._voice_session = None
        self._conversation = None
        if self.constitution is not None:
            try:
                self._conversation = self._create_conversation(self.constitution)
            except ConversationError as exc:  # The rest of SAM works without it.
                self.startup_warnings.append(f"Conversation is off: {exc}")

        # 5. Discover and register V1 built-in modules safely (no untrusted plugin execution)
        for builtin_mod in self.discover_builtin_modules():
            enabled_default = (
                not self.safe_mode if builtin_mod.module_id == "personality" else True
            )
            self.registry.register(
                builtin_mod,
                trusted_builtin=True,
                enabled=enabled_default,
            )
        mod_warnings = self.registry.apply_config(self.config.get("modules", {}))
        self.startup_warnings.extend(mod_warnings)

        # 5b. Dependency-aware, fault-isolated module initialization
        init_report = self.registry.initialize_all()
        for mod_id, info in init_report["blocked"].items():
            self.startup_warnings.append(
                f"Module '{mod_id}' blocked: {info['error']} Hint: {info['recovery']}"
            )
        for mod_id, err in init_report["failed"].items():
            self.startup_errors.append(f"Module '{mod_id}' failed to initialize: {err}")
            self.logger.error("Module '%s' failed initialization: %s", mod_id, err)

        # 6. Record non-sensitive runtime state marker (optional, fails softly)
        self._write_runtime_state(status="running")

        self.running = True
        self.startup_ms = (time.perf_counter() - t0) * 1000.0
        self.logger.info(
            "SAM started: version=%s roadmap=%s safe_mode=%s startup_ms=%.2f",
            __version__,
            ROADMAP_VERSION,
            self.safe_mode,
            self.startup_ms,
        )
        return self.health()

    # The parts, as the settings describe them. Creating one opens and loads nothing.

    def _create_memory(self) -> MemoryManager:
        cfg = self.config.get("memory", {})
        return MemoryManager(
            self.paths.data_dir / "memory",
            incognito=bool(cfg.get("incognito", False)),
            allow_init=False,
            allow_short_term_persistence=bool(cfg.get("allow_short_term_persistence", False)),
            vector_dim=int(cfg.get("vector_dim", 256)),
        )

    def _create_voice(self) -> VoiceManager:
        manager = create_voice_manager(
            self.config.get("voice", {}), self.paths.data_dir / "models" / "voice"
        )
        if self.config["modes"]["resource_mode"] == "low_resource":
            manager.saves_memory = True
        return manager

    def _create_avatar(self) -> Avatar:
        return Avatar(
            settings_from_config(self.config, self.paths.data_dir / "avatars"),
            guard=self._only_avatar,
        )

    def _create_conversation(self, constitution: PersonalityConstitution) -> ConversationEngine:
        return create_engine(
            self.config,
            self.paths.data_dir / "models" / "chat",
            constitution,
            memory=self.memory_manager,
            free_gpu_mb=self._free_gpu_mb,
            on_freed=self.forget_gpu_answer,
            free_ram_mb=lambda: psutil.virtual_memory().available / 2**20,
            memory_on=lambda: self.registry.get("memory").enabled,
            pc=lambda: self.pc_control,
        )

    def follow_config(self, config: dict[str, Any]) -> list[str]:
        """Let the running parts follow settings that were already checked and saved.

        Only what a change touches is rebuilt, so that a new tone of voice does not reload a
        model of several gigabytes. Standby is ended if it would use an old part. Returns
        problems in plain words.
        """
        old, self.config = self.config, config
        self._config_recovered = False
        problems: list[str] = []

        def changed(section: str, *keys: str) -> bool:
            before, after = old.get(section, {}), config.get(section, {})
            return any(before.get(k) != after.get(k) for k in keys or {*before, *after})

        saver = changed("modes", "resource_mode")
        spoken = {k: v for k, v in config["voice"].items() if k != "wake"}
        voice = saver or spoken != {k: v for k, v in old["voice"].items() if k != "wake"}
        on, off = self._switched_modules(config)
        # Memory that is no longer wanted closes before anything else goes on.
        if changed("memory") and self.memory_manager is not None:
            self.memory_manager.close()
            self.memory_manager = self._create_memory()
        if self._standby is not None and (voice or changed("voice") or "voice" in off):
            self._standby.stop()
            self._standby = None
        for module_id in off:
            self.registry.set_enabled(module_id, False)
        for module_id in on:
            self.registry.set_enabled(module_id, True)
        self.registry.initialize_all()
        if voice and self._voice_manager is not None:
            self._voice_manager.close()
            self._voice_manager = self._create_voice()

        models = changed(
            "conversation", "models", "own_server", "context_tokens", "keep_loaded_minutes"
        )
        talk = saver or models or "conversation" in on
        if self.constitution is not None and (talk or self._conversation is None):
            if self._conversation is not None:
                self._conversation.close()
                self._conversation = None
            try:
                self._conversation = self._create_conversation(self.constitution)
            except ConversationError as exc:
                problems.append(f"Conversation is off: {exc}")
        elif self._conversation is not None:
            self._conversation.follow(
                engine_settings(config),
                memory_link(
                    config, self.memory_manager, lambda: self.registry.get("memory").enabled
                ),
            )
        if (changed("avatar") or saver) and self._avatar is not None:
            problems += self._follow_avatar(old.get("avatar", {}))
        elif voice and self.avatar is not None and self.voice_manager is not None:
            self.voice_manager.speech_listener = self.avatar if self.avatar.is_open else None
        if self.logger is not None:
            self.logger.setLevel(str(config["logging"]["level"]))
        return problems

    def _switched_modules(self, config: dict[str, Any]) -> tuple[list[str], list[str]]:
        on, off = [], []
        for module_id, wanted in config.get("modules", {}).items():
            with suppress(ModuleRegistryError):  # A module that is not installed.
                record = self.registry.get(module_id)
                if record.enabled is not bool(wanted.get("enabled", True)):
                    (off if record.enabled else on).append(module_id)
        return on, off

    def _follow_avatar(self, old: dict[str, Any]) -> list[str]:
        """Show the avatar as the new settings say. It stays where the user moved it."""
        before = self._avatar
        if before is None:
            return []
        was_open, wanted = before.is_open, self.config["avatar"]
        before.close()
        self._avatar = self._create_avatar()
        moved, fresh = before.placement, self._avatar.placement
        self._avatar.placement = replace(
            fresh,
            height=moved.height if wanted["size"] == old.get("size") else fresh.height,
            position=moved.position
            if wanted["position"] == old.get("position")
            else fresh.position,
            always_on_top=moved.always_on_top
            if wanted["always_on_top"] == old.get("always_on_top")
            else fresh.always_on_top,
        )
        shows = wanted["enabled"] and (was_open or not old.get("enabled"))
        problem = self.open_avatar() if shows else None
        return [problem] if problem else []

    def discover_builtin_modules(self) -> list[BuiltinModule]:
        """Discover trusted V1 built-in modules without executing external plugins."""
        return [
            BuiltinModule(
                module_id="personality",
                name="Personality Constitution Loader",
                version=__version__,
                description="Read-only Rev 2.0 core identity with SHA-256 integrity verification.",
                health_fn=lambda: {
                    "ok": self.constitution is not None,
                    "revision": self.constitution.revision if self.constitution else None,
                    "safe_mode": self.safe_mode,
                },
            ),
            BuiltinModule(
                module_id="resources",
                name="Lazy Resource Monitor",
                version=__version__,
                description="On-demand read-only CPU, RAM, disk, battery, and optional GPU reader.",
                health_fn=self._resource_health_check,
            ),
            BuiltinModule(
                module_id="diagnostics",
                name="Local Diagnostics",
                version=__version__,
                description=(
                    "Read-only self-checks for configuration, modules, logging, and identity."
                ),
                health_fn=lambda: {"ok": True, "running": self.running},
            ),
            BuiltinModule(
                module_id="memory",
                name="Encrypted Local Memory Foundation",
                version=__version__,
                description=(
                    "Lazy encrypted SQLite + vector memory store (zero auto conversation capture)."
                ),
                health_fn=self._memory_health_check,
                shutdown_fn=self._shutdown_memory,
            ),
            BuiltinModule(
                module_id="voice",
                name="Push-to-Talk Voice",
                version=__version__,
                description=(
                    "Offline speech input and output; the microphone opens only on request."
                ),
                health_fn=self._voice_health_check,
                shutdown_fn=self._shutdown_voice,
            ),
            BuiltinModule(
                module_id="conversation",
                name="Conversation Engine",
                version=__version__,
                description="Local AI conversation; nothing is stored without a yes.",
                health_fn=self._conversation_health_check,
                shutdown_fn=self._shutdown_conversation,
            ),
            BuiltinModule(
                module_id="avatar",
                name="Desktop Avatar",
                version=__version__,
                description="Optional 2D figure that shows what SAM does; it records nothing.",
                health_fn=self._avatar_health_check,
                shutdown_fn=self._shutdown_avatar,
            ),
            BuiltinModule(
                module_id="pc_control",
                name="PC Control",
                version=__version__,
                description="Looks at the PC and acts on it, only with permission and a yes.",
                health_fn=self._pc_health_check,
                shutdown_fn=self._shutdown_pc,
            ),
        ]

    def _memory_health_check(self) -> dict[str, object]:
        if self.memory_manager is None:
            return {"ok": True, "status": "disabled"}
        st = self.memory_manager.inspect_status(verify=False)
        rec = st["recovery_artifacts"]
        return {
            "ok": not rec["recovery_required"],
            "initialized": bool(
                st["key_envelope"]["present"]
                and st["databases"]["primary_db_present"]
                and st["databases"]["vector_db_present"]
            ),
            "incognito": bool(st["filesystem"]["incognito"]),
            "recovery_required": bool(rec["recovery_required"]),
            "verification": str(st["verification"]["status"]),
        }

    def _shutdown_memory(self) -> None:
        if self.memory_manager is not None:
            self.memory_manager.close()

    @property
    def voice_manager(self) -> VoiceManager | None:
        """The voice manager, or None before start and while the voice module is off."""
        if self._voice_manager is None or not self.registry.get("voice").enabled:
            return None
        return self._voice_manager

    def _voice_health_check(self) -> dict[str, object]:
        """Missing optional voice files are reported but do not make SAM unhealthy."""
        if self.voice_manager is None:
            return {"ok": True, "status": "disabled"}
        st = self.voice_manager.status()
        return {
            "ok": True,
            "state": st["state"],
            "microphone_on": st["microphone_on"],
            "speech_to_text_ready": st["speech_to_text"]["ready"],
            "text_to_speech_ready": st["text_to_speech"]["ready"],
        }

    def create_standby(
        self,
        *,
        reply: Callable[[Transcript], str | SpokenAnswer | None],
        on_change: Callable[[ActivationState], None],
        on_problem: Callable[[str], None],
    ) -> StandbySession:
        """Prepare wake-word standby. The microphone stays closed until the session runs."""
        manager = self.voice_manager
        if manager is None:
            raise VoiceError("Voice is turned off. Turn it on with: sam modules --enable voice")
        config = self.config.get("voice", {})
        if not config.get("wake", {}).get("enabled", False):
            raise VoiceError("Wake word is turned off. Turn it on with: sam voice wake on")
        if self._standby is not None:
            self._standby.stop()  # Never two sessions.
        talk = self.config.get("conversation", {}) if self.conversation is not None else {}

        def changed(state: ActivationState) -> None:
            # Loading takes seconds, so it starts with standby, and again at a wake phrase if
            # the model was released meanwhile.
            # In low-resource mode it waits for the wake phrase.
            soon = state is ActivationState.WAKE_DETECTED or (
                state is ActivationState.STANDBY
                and self.config["modes"]["resource_mode"] != "low_resource"
            )
            if soon and self.conversation is not None:
                self.conversation.prepare()
            if self.avatar is not None:
                self.avatar.show_activation(state)
            on_change(state)

        def paused() -> None:
            if self.conversation is not None:
                self.conversation.warm_up(self._spoken_session(self.conversation))

        self._standby = create_standby(
            config,
            self.paths.data_dir / "models" / "voice",
            manager,
            reply=reply,
            on_change=changed,
            on_problem=on_problem,
            guard=self._only_standby,
            follow_up_s=float(talk.get("follow_up_seconds", 0)),
            barge_in=str(talk.get("barge_in", "off")),
            is_unfinished=is_unfinished if talk else lambda _text: False,
            on_pause=paused,
        )
        return self._standby

    @contextmanager
    def _only_standby(self) -> Iterator[None]:
        """Allow one standby per SAM folder. Windows frees the lock even after a crash."""
        lock = AdvisoryFileLock(self.paths.data_dir / "standby.lock", timeout_s=1.0)
        try:
            lock.acquire()
        except MemoryBusyError:
            raise VoiceBusyError(
                "Standby is already running in another window. Press Q there first."
            ) from None
        except OSError as exc:
            raise VoiceError(
                f"Standby could not create its lock file in the data folder "
                f"({type(exc).__name__})."
            ) from exc
        try:
            yield
        finally:
            lock.release()

    def wake_status(self) -> dict[str, Any]:
        """Describe wake-word settings and phrases. Loads no model and opens no microphone."""
        wake = self.config.get("voice", {}).get("wake", {})
        phrases = phrases_from_config(wake.get("phrases", {}))
        detector = SherpaWakeDetector(self.paths.data_dir / "models" / "voice" / "wake", phrases)
        return {
            "enabled": bool(wake.get("enabled", False)),
            "ready": not detector.missing() and bool(detector.phrases),
            "missing": detector.missing(),
            "phrases": [
                {
                    "name": p.phrase_id,
                    "say": p.text,
                    "enabled": p.enabled,
                    "problem": detector.problems.get(p.phrase_id),
                    "note": p.note or None,
                }
                for p in phrases
            ],
        }

    def save_wake_config(self, changes: dict[str, Any]) -> None:
        """Change the `voice.wake` section: checked, backed up, and written atomically."""
        self._refuse_if_damaged()
        voice = dict(self.config.get("voice", {}))
        voice["wake"] = dict(voice.get("wake", {})) | changes
        updated = self.config | {"voice": voice}
        self._save_changes(updated)

    def _shutdown_voice(self) -> None:
        if self._standby is not None:
            self._standby.stop()
            self._standby = None
        if self._voice_manager is not None:
            self._voice_manager.close()

    # Companion

    def companion_status(self) -> dict[str, Any]:
        """Describe modes and reactions to feelings. Nothing about the user's mood is kept."""
        companion = self.config.get("companion", {})
        modes = all_modes(companion.get("custom_modes", {}))
        described = self.constitution.modes if self.constitution else {}
        return {
            "mode": companion.get("custom_mode") or self.config["modes"]["personality_mode"],
            "settings": {
                key: companion.get(key) for key in (*COMPANION_SWITCHES, *COMPANION_CHOICES)
            },
            "style": {
                key: value
                for key, value in self.config["personality"].items()
                if key != "quiet_hours"
            },
            "modes": {
                name: mode.manner if mode.custom else described.get(name, "")
                for name, mode in modes.items()
            },
            "own_modes": sorted(name for name, mode in modes.items() if mode.custom),
            "privacy": "Moods are guesses from your words. They are never saved or logged.",
        }

    def save_companion_config(
        self,
        changes: dict[str, Any],
        *,
        mode: str | None = None,
        style: dict[str, str] | None = None,
    ) -> None:
        """Change the `companion` section, the built-in mode, or the style of talking.

        Checked, backed up, and written atomically. The personality itself is not a setting.
        """
        self._refuse_if_damaged()
        updated = self.config | {
            "companion": dict(self.config.get("companion", {})) | changes,
            "personality": dict(self.config["personality"]) | (style or {}),
        }
        if mode is not None:
            updated["modes"] = dict(self.config["modes"]) | {"personality_mode": mode}
        self._save_changes(updated)

    # Avatar

    @property
    def avatar(self) -> Avatar | None:
        """The avatar, or None before start and while the avatar module is off."""
        if self._avatar is None or not self.registry.get("avatar").enabled:
            return None
        return self._avatar

    def open_avatar(self, *, if_wanted: bool = True) -> str | None:
        """Show the avatar. Returns why that did not work, or None.

        With `if_wanted` nothing happens unless the user turned the avatar on.
        """
        if if_wanted and not self.config.get("avatar", {}).get("enabled", False):
            return None
        if self.avatar is None:
            return None if if_wanted else "The avatar module is turned off."
        if self.config["modes"]["resource_mode"] == "gaming_focus":
            return "The avatar stays away while the resource mode is gaming_focus."
        try:
            self.avatar.open()
        except AvatarError as exc:
            return str(exc)
        if self.voice_manager is not None:
            self.voice_manager.speech_listener = self.avatar  # Moves the mouth.
        return None

    def toggle_avatar(self) -> str | None:
        """Minimize the avatar, bring it back, or open it. Returns a problem or None."""
        if self.avatar is not None and self.avatar.is_open:
            self.avatar.toggle()
            return None
        return self.open_avatar(if_wanted=False)

    def show_mood(self, session: Session, state: AvatarState | None = None) -> None:
        """Let the avatar's face fit the conversation. It never changes an answer."""
        if self.avatar is None or self.conversation is None:
            return
        feelings = self.conversation.settings.companion
        self.avatar.feel(expression_for(session.mood, feelings))
        if state is not None:
            self.avatar.show_state(state)

    @contextmanager
    def _only_avatar(self) -> Iterator[None]:
        """Allow one avatar per SAM folder. Windows frees the lock even after a crash."""
        lock = AdvisoryFileLock(self.paths.data_dir / "avatar.lock", timeout_s=0.5)
        try:
            lock.acquire()
        except MemoryBusyError:
            raise AvatarError("The avatar is already shown by another SAM window.") from None
        except OSError as exc:
            raise AvatarError(
                f"The avatar could not create its lock file ({type(exc).__name__})."
            ) from exc
        try:
            yield
        finally:
            lock.release()

    def avatar_status(self) -> dict[str, Any]:
        """Describe the avatar settings. Opens no window."""
        avatar = self.config.get("avatar", {})
        return {
            "enabled": bool(avatar.get("enabled", False)),
            "character": avatar.get("character"),
            "characters": available_characters(self.paths.data_dir / "avatars"),
            "size": avatar.get("size"),
            "position": avatar.get("position"),
            "settings": {
                key: avatar.get(key)
                for key in (*AVATAR_SWITCHES, *AVATAR_CHOICES)
                if key != "enabled"
            },
            "privacy": "The avatar records nothing and never looks at your screen.",
        }

    def save_avatar_config(self, changes: dict[str, Any]) -> None:
        """Change the `avatar` section: checked, backed up, and written atomically."""
        self._refuse_if_damaged()
        updated = self.config | {"avatar": dict(self.config.get("avatar", {})) | changes}
        self._save_changes(updated)

    def _avatar_health_check(self) -> dict[str, object]:
        if self.avatar is None:
            return {"ok": True, "status": "disabled"}
        return {"ok": True, "shown": self.avatar.is_open, "problem": self.avatar.problem}

    def _shutdown_avatar(self) -> None:
        if self._avatar is None:
            return
        self._avatar.close()
        before, after = self._avatar.settings.placement, self._avatar.placement
        if after == before or self._config_recovered:
            return
        moved = {
            "size": after.height,
            "position": None if after.position is None else list(after.position),
            "always_on_top": after.always_on_top,
        }
        try:
            with self._settings_lock():
                # Read again: another window may have changed other settings meanwhile.
                latest = self.config_manager.load(recover=True)
                if not latest.recovered:
                    avatar = dict(latest.config.get("avatar", {})) | moved
                    self.config_manager.save(latest.config | {"avatar": avatar})
        except ConfigError as exc:
            if self.logger:
                self.logger.warning("The place of the avatar was not saved: %s", exc)

    # PC control

    @property
    def pc_control(self) -> PCControl | None:
        """PC control, or None before start and while the module is off. Loaded when needed."""
        if self.safe_mode or not self.config or not self.registry.get("pc_control").enabled:
            return None
        if self._pc is None:
            from sam.pc_control.control import PCControl
            from sam.vision.eyes import Eyes

            eyes = Eyes(on_sight=self._show_sight, can_describe=self.can_describe_pictures)
            self._pc = PCControl(self.pc_policy, self.paths.data_dir / "pc", eyes=eyes)
        return self._pc

    def can_describe_pictures(self) -> bool:
        """True if the part of the AI model that understands pictures is installed."""
        return self.conversation is not None and self.conversation.sight is not None

    def _show_sight(self, what: str, on: bool) -> None:
        """Never look without a sign: a line in the terminal, and an eye next to the avatar."""
        if self.avatar is not None:
            self.avatar.looking(on)
        if self.sight_listener is not None:
            self.sight_listener(what, on)
        if what == "the camera":
            line = f"[The camera is {'ON' if on else 'off'}]"
        elif on:
            line = f"[SAM looks at {what} now, once]"
        else:
            return
        if sys.stderr is not None:
            print(line, file=sys.stderr, flush=True)

    def vision_status(self) -> dict[str, Any]:
        """Describe what SAM can see with. Looks at nothing and opens no camera."""
        permissions = self.config.get("pc", {}).get("permissions", {})
        on = bool(self.config.get("pc", {}).get("enabled", False))
        pc = self.pc_control
        hindi = "PC control is turned off." if pc is None else pc.eyes.hindi.problem()
        return {
            "may": {area: on and bool(permissions.get(area, False))
                    for area in ("screen", "input", "camera", "documents")},
            "reads_english": "with the text recognition of Windows",
            "reads_hindi_in_pictures": hindi or "with Tesseract",
            "describes_pictures": self.can_describe_pictures()
            or "not installed: the picture part of the AI model",
            "privacy": "SAM looks only when you ask, once each time, and shows it. A picture stays "
            "in memory for five minutes and is never saved or sent anywhere.",
        }  # fmt: skip

    def pc_policy(self) -> Policy:
        """Read what the user allows right now, so that taking a permission back works at once.

        Damaged settings allow nothing.
        """
        latest = self.config_manager.load(recover=True)
        module = latest.config.get("modules", {}).get("pc_control", {})
        if latest.recovered or self.safe_mode or module.get("enabled") is False:
            return Policy()
        return Policy.from_config(latest.config, self.protected)

    @property
    def protected(self) -> Protected:
        """Places that nobody can allow SAM to touch."""
        if self._protected is None:
            self._protected = Protected.usual(self.paths.root)
        return self._protected

    def pc_status(self) -> dict[str, Any]:
        """Describe what SAM may do on the PC."""
        pc = self.config.get("pc", {})
        freely = pc.get("open_apps") == "any" and pc.get("confirm") == "changes"
        asks = "every change except opening an app" if freely else "every change"
        return {
            "enabled": bool(pc.get("enabled", False)),
            "permissions": dict(pc.get("permissions", {})),
            "ask_before": pc.get("confirm"),
            "open_apps": pc.get("open_apps", "listed"),
            "folders": list(pc.get("folders", [])),
            "apps": list(pc.get("apps", [])),
            "sites": list(pc.get("sites", [])),
            "workflows": sorted(pc.get("workflows", {})),
            "privacy": f"SAM asks before {asks}, and writes what it did to a local log.",
        }

    def save_pc_config(self, changes: dict[str, Any]) -> None:
        """Change the `pc` section: checked, backed up, and written atomically.

        Only the user's own commands call this. Nothing in a conversation or workflow can.
        """
        self._refuse_if_damaged()
        self._save_changes(self.config | {"pc": dict(self.config.get("pc", {})) | changes})

    def _pc_health_check(self) -> dict[str, object]:
        """Starts nothing: PC control has no work in the background."""
        return {"ok": True, "enabled": bool(self.config.get("pc", {}).get("enabled", False))}

    def _shutdown_pc(self) -> None:
        if self._pc is not None:
            self._pc.close()
            self._pc = None

    @contextmanager
    def _settings_lock(self) -> Iterator[None]:
        lock = AdvisoryFileLock(self.paths.data_dir / "settings.lock", timeout_s=3.0)
        try:
            lock.acquire()
        except (MemoryBusyError, OSError):
            raise ConfigError("Another SAM window is saving settings. Please try again.") from None
        try:
            yield
        finally:
            lock.release()

    def _save_changes(self, updated: dict[str, Any]) -> Path | None:
        """Save what differs from the settings this SAM knows, on top of the newest file.

        Another window may have changed other settings meanwhile, such as taken permissions back.
        """
        with self._settings_lock():
            latest = self.config_manager.load(recover=False).config
            merged: dict[str, Any] = rebase(self.config, updated, latest)
            pc = merged.get("pc", {})
            if pc != latest.get("pc", {}):
                online = pc.get("enabled") is True and pc["permissions"].get("browser") is True
                merged["modes"]["network_mode"] = "online_approved" if online else "offline"
            backup = self.config_manager.save(merged)
        self.config = merged
        return backup

    def _refuse_if_damaged(self) -> None:
        if self._config_recovered:
            raise ConfigError(
                "The settings file is damaged, so SAM did not change it. "
                "Fix it, or start fresh with: sam config --reset"
            )

    # Conversation

    @property
    def conversation(self) -> ConversationEngine | None:
        """The engine, or None before start, in safe mode, and while the module is off."""
        if self._conversation is None or not self.registry.get("conversation").enabled:
            return None
        return self._conversation

    def _free_gpu_mb(self) -> float | None:
        """Free graphics memory, asked anew only if the last answer is over two seconds old.

        One start of a model asks several times, and each question starts a program.
        """
        if self.resource_monitor is None:
            return None
        with self._gpu_lock:
            if time.monotonic() - self._gpu_asked > _GPU_ANSWER_S:
                gpu = self.resource_monitor.gpu()
                self._gpu_free = float(gpu["memory_free_mb"]) if gpu.get("available") else None
                self._gpu_asked = time.monotonic()
            return self._gpu_free

    def forget_gpu_answer(self) -> None:
        """Something was just loaded or freed, so the next check must ask again."""
        self._gpu_asked = float("-inf")

    def conversation_status(self) -> dict[str, Any]:
        """Describe models and memory use. Starts, loads, and unlocks nothing."""
        engine = self.conversation
        if engine is None:
            return {"enabled": False, "ready": False}
        problems = engine.problems()
        return {
            "enabled": True,
            "ready": any(problem is None for problem in problems.values()),
            "models": [{"name": n, "problem": p} for n, p in problems.items()],
            "memory": engine.memory.available(),
        }

    def _conversation_health_check(self) -> dict[str, object]:
        """A missing optional model is reported by `sam chat status`, not as a fault."""
        if self.conversation is None:
            return {"ok": True, "status": "disabled"}
        return {"ok": True, "memory": self.conversation.memory.available()}

    def _shutdown_conversation(self) -> None:
        self._voice_session = None
        if self._conversation is not None:
            self._conversation.close()

    def talk_session(self) -> Session | None:
        """The one conversation of this run, shared by voice and the window. RAM only."""
        engine = self.conversation
        return None if engine is None else self._spoken_session(engine)

    def _spoken_session(self, engine: ConversationEngine) -> Session:
        if self._voice_session is None:
            self._voice_session = engine.new_session()
        return self._voice_session

    def quiet_answer(self, heard: Transcript) -> MutingAnswer | PausingAnswer | None:
        """The answer to "mic off" or "be quiet", which also does it. None for other talk.

        No model decides this, so SAM never says that the microphone is off while it is on.
        """
        wanted = wants_quiet(heard.text)
        if wanted is None:
            return None
        if (engine := self.conversation) is not None:
            language = engine.set_aside(self._spoken_session(engine), heard.text)
        else:
            hindi = heard.language == "hi"
            language = Language("hindi" if hindi else "english", devanagari=hindi)
        kind = MutingAnswer if wanted is Quiet.MIC_OFF else PausingAnswer
        return kind(say(wanted.value, language))

    def answer_aloud(
        self,
        heard: Transcript,
        *,
        on_sentence: Callable[[str], None],
        on_problem: Callable[[str], None],
    ) -> SpokenAnswer | None:
        """Start an answer to recognized speech. None if there is no conversation engine."""
        engine = self.conversation
        if engine is None:
            return None
        session = self._spoken_session(engine)
        try:
            reply = engine.ask(session, heard.text, spoken=True)
            self.show_mood(session)
        except ConversationError as exc:
            on_problem(str(exc))
            return None
        hindi = heard.language == "hi"
        excuse = say("cannot_answer", Language("hindi" if hindi else "english", devanagari=hindi))
        return SpokenReply(
            reply, excuse=excuse, on_sentence=on_sentence, on_problem=on_problem
        )

    def reply_to_voice(
        self,
        heard: Transcript,
        *,
        on_sentence: Callable[[str], None],
        on_problem: Callable[[str], None],
    ) -> str | SpokenAnswer:
        """What SAM says to recognized speech in standby. `on_sentence` gets every line."""
        answer: str | SpokenAnswer | None = self.quiet_answer(heard)
        if answer is not None:
            pass  # Comes first: it must work without a model, too.
        elif self.text_handler is not None:
            answer = self.submit_text(heard.text, source="wake_word")
        else:
            answer = self.answer_aloud(heard, on_sentence=on_sentence, on_problem=on_problem)
        if answer is None:
            answer = _NO_ANSWER[heard.language]
        if isinstance(answer, str):
            on_sentence(answer)
        return answer

    def submit_text(self, text: str, *, source: str) -> str | None:
        """Return SAM's whole answer to approved user text, or None without an AI model.

        Text is neither logged nor written to memory here.
        """
        if self.text_handler is not None:
            return self.text_handler(text, source)
        engine = self.conversation
        if engine is None:
            return None
        try:
            with engine.ask(self._spoken_session(engine), text) as reply:
                return "".join(reply)
        except ModelUnavailableError:
            return None

    def _resource_health_check(self) -> dict[str, object]:
        if self.resource_monitor is None:
            return {"ok": False, "error": "resource monitor not initialized"}
        snap = self.resource_monitor.snapshot(include_gpu=False, disk_path=str(self.paths.root))
        return {
            "ok": True,
            "recommended_resource_mode": snap.recommended_resource_mode,
            "ram_available_mb": round(snap.ram_available_mb, 1),
        }

    def _write_runtime_state(self, *, status: str) -> None:
        try:
            payload = {
                "app": APP_NAME,
                "version": __version__,
                "roadmap_version": ROADMAP_VERSION,
                "status": status,
                "pid": os.getpid(),
                "safe_mode": self.safe_mode,
                "updated_utc": datetime.now(tz=UTC).isoformat(),
            }
            atomic_write_json(self.paths.runtime_state_file, payload)
        except OSError as exc:
            self.startup_warnings.append(f"Could not write runtime state file: {exc}")

    def health(self) -> dict[str, Any]:
        """Return structured health status without throwing on partial failures."""
        mod_health = self.registry.check_health() if self.running or self.config else {}
        all_mods_ok = all(bool(item.get("ok", True)) for item in mod_health.values())
        ok = self.running and not self.safe_mode and all_mods_ok
        modes = self.config.get("modes", {}) if self.config else {}
        return {
            "ok": ok,
            "status": "safe_mode" if self.safe_mode else ("healthy" if ok else "degraded"),
            "app": APP_NAME,
            "version": __version__,
            "roadmap_version": ROADMAP_VERSION,
            "running": self.running,
            "safe_mode": self.safe_mode,
            "modes": modes,
            "config_source": self.config_source,
            "personality_loaded": self.constitution is not None,
            "personality_revision": self.constitution.revision if self.constitution else None,
            "startup_ms": round(self.startup_ms, 2),
            "warnings": list(self.startup_warnings),
            "errors": list(self.startup_errors),
            "modules": mod_health,
        }

    def diagnose(self, *, include_gpu: bool = False) -> dict[str, Any]:
        """Run complete read-only self-diagnostics and record elapsed duration."""
        diag_t0 = time.perf_counter()
        started_here = False
        if not self.running:
            self.start()
            started_here = True
        try:
            resources: dict[str, Any]
            try:
                if self.resource_monitor is None:
                    raise ResourceMonitorError("Resource monitor unavailable.")
                resources = self.resource_monitor.snapshot(
                    include_gpu=include_gpu,
                    disk_path=str(self.paths.root),
                ).to_dict()
            except ResourceMonitorError as exc:
                resources = {"error": str(exc)}
                self.startup_warnings.append(str(exc))

            health = self.health()
            diagnose_ms = round((time.perf_counter() - diag_t0) * 1000.0, 2)
            return {
                "ok": bool(health["ok"]),
                "diagnose_ms": diagnose_ms,
                "health": health,
                "environment": {
                    "python_version": platform.python_version(),
                    "os": f"{platform.system()} {platform.release()} ({platform.version()})",
                    "machine": platform.machine(),
                },
                "personality": (
                    self.constitution.summary(
                        active_mode=str(
                            self.config.get("modes", {}).get("personality_mode", "companion")
                        )
                    )
                    if self.constitution
                    else {"integrity_verified": False, "error": "Safe mode active"}
                ),
                "modules": self.registry.list_modules(),
                "module_graph": self.registry.diagnose_graph(),
                "resources": resources,
                "log_file_exists": self.paths.log_file.exists(),
            }
        finally:
            if started_here:
                self.shutdown()

    def set_module_enabled(self, module_id: str, enabled: bool) -> dict[str, Any]:
        """Safely enable/disable a registered module and persist config atomically."""
        if not self.running:
            self.start()
        try:
            record = self.registry.set_enabled(module_id, enabled)
            updated = dict(self.config)
            modules_map = dict(updated.get("modules", {}))
            modules_map[module_id] = {"enabled": enabled}
            updated["modules"] = modules_map
            backup_path = self._save_changes(updated)
            if self.logger:
                self.logger.info("Module '%s' set enabled=%s", module_id, enabled)
            return {
                "ok": True,
                "module": record.to_summary(),
                "backup": str(backup_path) if backup_path else None,
            }
        except SamError as exc:
            if self.logger:
                self.logger.warning("Failed updating module '%s': %s", module_id, exc)
            return {"ok": False, "error": str(exc)}

    def shutdown(self) -> dict[str, Any]:
        """Shut down cleanly and flush/close all log handlers."""
        if not self.running:
            return {"ok": True, "status": "already_stopped"}

        if self.logger:
            self.logger.info("SAM shutting down cleanly.")
        shutdown_report = self.registry.shutdown_all()
        if not shutdown_report["ok"] and self.logger:
            self.logger.warning(
                "Module shutdown reported errors: %s", shutdown_report["errors"]
            )
        self._write_runtime_state(status="stopped")
        self.running = False
        if self.logger:
            close_logging(self.logger)
            self.logger = None
        return {"ok": True, "status": "stopped"}
