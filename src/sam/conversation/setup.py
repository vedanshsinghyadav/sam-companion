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


def create_engine(
    config: dict[str, Any],
    models_dir: Path,
    constitution: PersonalityConstitution,
    *,
    memory: MemoryManager | None = None,
    free_gpu_mb: Callable[[], float | None],
    free_ram_mb: Callable[[], float],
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
            keep_loaded_s=float(cfg.get("keep_loaded_minutes", 5)) * 60,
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
    personality = config.get("personality", {})
    defaults = EngineSettings()
    companion = CompanionSettings(**config.get("companion", {}))
    return ConversationEngine(
        models,
        constitution,
        pc=pc,
        sight=sight,
        memory=MemoryLink(
            memory, enabled=lambda: bool(cfg.get("use_memory", True)) and memory_on()
        ),
        settings=EngineSettings(
            context_tokens=context_tokens,
            max_reply_tokens=int(cfg.get("max_reply_tokens", 320)),
            temperature=float(cfg.get("temperature", 0.7)),
            first_wait_s=float(cfg.get("first_wait_seconds", 60)),
            next_wait_s=float(cfg.get("next_wait_seconds", 20)),
            idle_s=float(cfg.get("session_idle_minutes", 30)) * 60,
            mode=companion.custom_mode
            or str(config.get("modes", {}).get("personality_mode", defaults.mode)),
            companion=companion,
            style={k: personality.get(k, v) for k, v in defaults.style.items()},
        ),
    )
