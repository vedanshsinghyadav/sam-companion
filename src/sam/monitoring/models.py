"""Which AI models are in memory, what they need, and how to free them.

There is no background thread here. A question about the graphics card is asked only when a
model is loaded or the user wants a full check. Only SAM's own models are ever ended.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import psutil

from sam.conversation.errors import ConversationError
from sam.core.errors import SamError
from sam.voice.errors import VoiceBusyError

if TYPE_CHECKING:
    from sam.core.app import SamApp

logger = logging.getLogger("sam.models")

LISTENING, SPEAKING = "speech_to_text", "text_to_speech"


class ModelError(SamError):
    """A model could not be loaded or freed now. The text is meant for the user."""


@dataclass(frozen=True, slots=True)
class ModelState:
    model_id: str
    name: str
    job: str
    loaded: bool
    in_use: bool
    needs_mb: int
    place: str  # `graphics card`, `main memory`, or empty while that is not known.
    problem: str | None
    can_load: bool = True  # False for a server of the user, which SAM does not control.


@dataclass(frozen=True, slots=True)
class Usage:
    """What SAM and the programs she started use right now."""

    memory_mb: float
    cpu_percent: float
    programs: int
    free_mb: float
    total_mb: float


def _free_mb() -> float:
    return psutil.virtual_memory().available / 2**20


class ModelManager:
    """Loads and frees SAM's models one at a time, for the person who asks."""

    def __init__(self, app: SamApp, *, free_mb: Callable[[], float] = _free_mb) -> None:
        self._app = app
        self._free_mb = free_mb
        self._seen: dict[int, psutil.Process] = {}

    # What there is

    def _chat(self) -> list[Any]:
        engine = self._app.conversation
        if engine is None:
            return []
        return [*engine.models, *([engine.sight] if engine.sight else [])]

    def _chat_id(self, model: Any) -> str:
        return f"{'see' if getattr(model, 'picture_file', None) else 'chat'}:{model.name}"

    def states(self, *, full: bool = False) -> list[ModelState]:
        """Describe every model. `full` also checks whether it would fit in memory now."""
        found = []
        for model in self._chat():
            own = hasattr(model, "missing")
            if own:
                gaps = model.missing()
                problem = f"Not installed: {', '.join(gaps)}" if gaps else None
                loaded, busy = model.is_loaded, model.in_use
                needs = 0 if gaps else model.required_mb
                place = {True: "graphics card", False: "main memory"}.get(model.on_gpu, "")
            else:
                problem, loaded, busy, needs, place = None, False, False, 0, "your own server"
            if full and problem is None:
                problem = model.problem()
            found.append(
                ModelState(
                    self._chat_id(model), model.name,
                    "looks at pictures" if getattr(model, "picture_file", None) else "talks",
                    loaded, busy, needs, place if loaded or not own else "", problem, own,
                )
            )  # fmt: skip
        voice = self._app.voice_manager
        if voice is not None:
            for model_id, engine, job in (
                (LISTENING, voice.stt, "understands speech"),
                (SPEAKING, voice.tts, "speaks"),
            ):
                gaps = engine.missing()
                problem = f"Not installed: {', '.join(gaps)}" if gaps else None
                free, needs = self._free_mb(), engine.required_ram_mb
                if full and problem is None and not engine.is_loaded and free < needs:
                    problem = f"Needs about {needs} MB, and {free:.0f} MB is free."
                found.append(
                    ModelState(
                        model_id, engine.model_name, job, engine.is_loaded,
                        engine.is_loaded and voice.state in ("transcribing", "speaking"),
                        engine.required_ram_mb, "main memory" if engine.is_loaded else "", problem,
                    )
                )  # fmt: skip
        return found

    def usage(self) -> Usage:
        """Add up SAM and the programs she started. Never looks at the graphics card."""
        me = psutil.Process()
        now = {p.pid: p for p in (me, *me.children(recursive=True))}
        # The same objects are kept, because CPU use is counted from the last question on.
        self._seen = {pid: self._seen.get(pid, p) for pid, p in now.items()}
        memory = cpu = 0.0
        for process in self._seen.values():
            try:
                memory += process.memory_info().rss / 2**20
                cpu += process.cpu_percent()
            except psutil.Error:  # It has just ended.
                continue
        ram = psutil.virtual_memory()
        cores = psutil.cpu_count() or 1
        return Usage(
            memory, min(100.0, cpu / cores), len(self._seen),
            ram.available / 2**20, ram.total / 2**20,
        )  # fmt: skip

    # What the user asks for

    def load(self, model_id: str) -> None:
        """Bring one model into memory. Another AI model of the same kind goes first."""
        if model_id in (LISTENING, SPEAKING):
            self._voice().load_model(listening=model_id == LISTENING)
            return
        model = self._find(model_id)
        if not hasattr(model, "missing"):
            raise ModelError("This model belongs to your own server. Please load it there.")
        if model.is_loaded:
            return
        for other in self._chat():
            loaded = other is not model and hasattr(other, "release") and other.is_loaded
            if loaded and not other.release():
                raise ModelError(f"'{other.name}' is answering. Please try again after that.")
        self._app.forget_gpu_answer()
        if problem := model.problem():
            raise ModelError(problem)
        if not model.stays_loaded:
            raise ModelError("This model is loaded for each answer and freed right after it.")
        model.prepare()

    def unload(self, model_id: str) -> None:
        """Free one model, unless it is at work."""
        if model_id in (LISTENING, SPEAKING):
            if not self._voice().free_model(listening=model_id == LISTENING):
                raise ModelError("SAM is listening or speaking. Please try again after that.")
            return
        model = self._find(model_id)
        if not hasattr(model, "release"):
            raise ModelError("This model belongs to your own server. Please free it there.")
        if not model.release():
            raise ModelError(f"'{model.name}' is answering. Please try again after that.")
        self._app.forget_gpu_answer()

    def relieve(self, *, least_free_mb: float | None = None) -> list[str]:
        """Free unused models if the computer is short of memory. Returns their names.

        Other programs are never touched.
        """
        if least_free_mb is None:
            resources = self._app.config.get("resources", {})
            least_free_mb = float(resources.get("low_ram_free_mb", 2048))
        freed: list[str] = []
        candidates = [s for s in self.states() if s.loaded and not s.in_use and s.can_load]
        # Main memory is what is short, so a model on the graphics card goes last.
        for state in sorted(candidates, key=lambda s: s.place == "graphics card"):
            if self._free_mb() >= least_free_mb:
                break
            try:
                self.unload(state.model_id)
            except (ModelError, ConversationError, VoiceBusyError):
                continue  # It came into use just now.
            freed.append(state.name)
        if freed:
            logger.info("Little free memory, so unused models were freed: %s.", ", ".join(freed))
        return freed

    def _find(self, model_id: str) -> Any:
        for model in self._chat():
            if self._chat_id(model) == model_id:
                return model
        raise ModelError(f"There is no model '{model_id}'.")

    def _voice(self) -> Any:
        voice = self._app.voice_manager
        if voice is None:
            raise ModelError("Voice is turned off.")
        return voice
