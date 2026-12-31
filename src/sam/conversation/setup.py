"""Build the conversation engine from the validated settings. Starts and loads nothing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sam.companion.adapt import CompanionSettings
from sam.conversation.engine import ConversationEngine, EngineSettings, PCLink
from sam.conversation.interfaces import ChatModel
from sam.conversation.local_server import LocalServerModel
from sam.conversation.managed_server import ManagedServerModel
from sam.conversation.recall import MemoryLink
from sam.memory.manager import MemoryManager
from sam.personality.loader import PersonalityConstitution

_SIGHT_TOKENS = 6144  # A picture alone takes over a thousand.
_LOW_RESOURCE_KEEP_MIN = 1.0  # An unused model goes earlier in the low-resource mode.


def keep_loaded_s(config: dict[str, Any]) -> float:
    """How long a model stays in memory after its last answer."""
    minutes = float(config.get("conversation", {}).get("keep_loaded_minutes", 5))
    if config.get("modes", {}).get("resource_mode") == "low_resource":
        minutes = min(minutes, _LOW_RESOURCE_KEEP_MIN)
    return minutes * 60


def engine_settings(config: dict[str, Any]) -> EngineSettings:
    """Everything about talking that needs no other model."""
    cfg, personality = config.get("conversation", {}), config.get("personality", {})
    defaults = EngineSettings()
    companion = CompanionSettings(**config.get("companion", {}))
    return EngineSettings(
        context_tokens=int(cfg.get("context_tokens", 4096)),
        max_reply_tokens=int(cfg.get("max_reply_tokens", 320)),
        temperature=float(cfg.get("temperature", 0.7)),
        first_wait_s=float(cfg.get("first_wait_seconds", 60)),
        next_wait_s=float(cfg.get("next_wait_seconds", 20)),
        idle_s=float(cfg.get("session_idle_minutes", 30)) * 60,
        mode=companion.custom_mode
        or str(config.get("modes", {}).get("personality_mode", defaults.mode)),
        companion=companion,
        style={k: personality.get(k, v) for k, v in defaults.style.items()},
    )


def memory_link(
    config: dict[str, Any], memory: MemoryManager | None, memory_on: Callable[[], bool]
) -> MemoryLink:
    wanted = bool(config.get("conversation", {}).get("use_memory", True))
    return MemoryLink(memory, enabled=lambda: wanted and memory_on())


def create_engine(
    config: dict[str, Any],
    models_dir: Path,
    constitution: PersonalityConstitution,
    *,
    memory: MemoryManager | None = None,
    free_gpu_mb: Callable[[], float | None],
    free_ram_mb: Callable[[], float],
    on_freed: Callable[[], None] = lambda: None,
    memory_on: Callable[[], bool] = lambda: True,
    pc: Callable[[], PCLink | None] = lambda: None,
) -> ConversationEngine:
    """Use the user's own server first, if one is set, then the installed models in order."""
    cfg = config.get("conversation", {})
    context_tokens = int(cfg.get("context_tokens", 4096))
    models: list[ChatModel] = []
    gaming = config.get("modes", {}).get("resource_mode") == "gaming_focus"
    server = cfg.get("own_server")
    if server:
        models.append(LocalServerModel(str(server["url"]), str(server["model"])))
    models += [
        ManagedServerModel(
            str(name),
            models_dir,
            context_tokens=context_tokens,
            keep_loaded_s=keep_loaded_s(config),
            free_gpu_mb=free_gpu_mb,
            free_ram_mb=free_ram_mb,
            paused="Gaming mode is on, so SAM starts no AI model." if gaming else "",
        )
        for name in cfg.get("models", [])
    ]
    names = [str(name) for name in cfg.get("models", [])]
    able = next((n for n in names if (models_dir / f"{n}.mmproj.gguf").is_file()), None)
    sight = ManagedServerModel(
        able,
        models_dir,
        context_tokens=max(context_tokens, _SIGHT_TOKENS),
        keep_loaded_s=0,  # Freed right after the answer, so that the usual model fits again.
        free_gpu_mb=free_gpu_mb,
        free_ram_mb=free_ram_mb,
        paused="Gaming mode is on, so SAM starts no AI model." if gaming else "",
        sees=True,
    ) if able else None  # fmt: skip
    return ConversationEngine(
        models,
        constitution,
        pc=pc,
        sight=sight,
        on_freed=on_freed,
        memory=memory_link(config, memory, memory_on),
        settings=engine_settings(config),
    )
