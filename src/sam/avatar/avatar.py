"""The avatar as the rest of SAM sees it: tell it what happens, and it never fails back."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sam.avatar.animator import AnimationSettings, Animator
from sam.avatar.character import find_character, load_character
from sam.avatar.expressions import AvatarState, Expression
from sam.avatar.window import AvatarWindow, Placement
from sam.voice.activation import MICROPHONE_STATES, ActivationState
from sam.voice.interfaces import AudioClip

logger = logging.getLogger("sam.avatar")

_STATES = {
    ActivationState.DISABLED: AvatarState.IDLE,
    ActivationState.STANDBY: AvatarState.IDLE,
    ActivationState.WAKE_DETECTED: AvatarState.LISTENING,
    ActivationState.LISTENING: AvatarState.LISTENING,
    ActivationState.PROCESSING: AvatarState.THINKING,
    ActivationState.SPEAKING: AvatarState.SPEAKING,
    ActivationState.INTERRUPTIBLE: AvatarState.SPEAKING,
    ActivationState.RETURNING: AvatarState.IDLE,
    ActivationState.MUTED: AvatarState.MUTED,
    ActivationState.ERROR: AvatarState.ERROR,
}


@dataclass(frozen=True, slots=True)
class AvatarSettings:
    character: str
    own_characters: Path
    placement: Placement
    animation: AnimationSettings


def settings_from_config(config: dict[str, Any], own_characters: Path) -> AvatarSettings:
    """Read the checked `avatar` section."""
    avatar = config.get("avatar", {})
    position = avatar.get("position")
    saving = config.get("modes", {}).get("resource_mode") in ("eco", "low_resource")
    performance = avatar.get("performance", "auto")
    return AvatarSettings(
        character=str(avatar.get("character", "samriddhi")),
        own_characters=own_characters,
        placement=Placement(
            height=int(avatar.get("size", 360)),
            position=None if position is None else (position[0], position[1]),
            always_on_top=bool(avatar.get("always_on_top", True)),
            click_through=bool(avatar.get("click_through", False)),
        ),
        animation=AnimationSettings(
            animation=bool(avatar.get("animation", True)),
            idle_motion=bool(avatar.get("idle_motion", True)),
            lip_sync=bool(avatar.get("lip_sync", True)),
            intensity=str(avatar.get("intensity", "balanced")),
            saver=performance == "saver" or (performance == "auto" and saving),
        ),
    )


class Avatar:
    """One figure on the desktop. Safe to use from any thread, and harmless while closed."""

    def __init__(
        self,
        settings: AvatarSettings,
        *,
        guard: Callable[[], AbstractContextManager[object]] = nullcontext,
        hidden: bool = False,
    ) -> None:
        self.settings = settings
        self.placement = settings.placement  # The newest one, also after closing.
        self._guard = guard  # Held while open; raises if another program shows an avatar.
        self._hidden = hidden
        self._lock = threading.RLock()
        self._window: AvatarWindow | None = None
        self._held: AbstractContextManager[object] | None = None
        self._animator: Animator | None = None

    @property
    def is_open(self) -> bool:
        window = self._window
        return window is not None and window.is_open

    @property
    def animator(self) -> Animator | None:
        return self._animator if self.is_open else None

    @property
    def problem(self) -> str | None:
        """Why the window ended by itself, or None."""
        return None if self._window is None else self._window.error

    def open(self) -> None:
        """Show the figure. Raises AvatarError if that is not possible."""
        with self._lock:
            if self.is_open:
                return
            self.close()  # Leaves nothing behind if the user closed the window.
            folder = find_character(self.settings.character, self.settings.own_characters)
            character = load_character(folder)
            held = self._guard()
            held.__enter__()
            self._held = held
            try:
                self._animator = Animator(self.settings.animation)
                self._window = AvatarWindow(
                    character, self._animator, self.placement, hidden=self._hidden
                )
                self._window.open()
            except BaseException:
                self.close()
                raise
            logger.info("Avatar shown: %s.", character.name)

    def close(self) -> None:
        """Remove the figure and free everything. Safe to call at any time."""
        with self._lock:
            window, self._window = self._window, None
            if window is not None:
                window.close()
                self.placement = window.placement
            held, self._held = self._held, None
            if held is not None:
                held.__exit__(None, None, None)

    def toggle(self) -> None:
        """Minimize the figure or bring it back. Opens it again if the user closed it."""
        with self._lock:
            if self._window is not None and self.is_open:
                self._window.toggle()
            else:
                self.open()

    # What happens in SAM

    def show_activation(self, state: ActivationState) -> None:
        """Follow the states of `sam voice standby`."""
        self.show_state(_STATES[state], microphone=state in MICROPHONE_STATES)

    def show_state(self, state: AvatarState, *, microphone: bool = False) -> None:
        self._tell(lambda animator: animator.set_state(state, microphone=microphone))

    def looking(self, on: bool) -> None:
        """Show that SAM looks at the screen or through the camera right now."""
        self._tell(lambda animator: animator.look(on))

    def feel(self, expression: Expression) -> None:
        self._tell(lambda animator: animator.feel(expression))

    def speaking(self, clip: AudioClip) -> None:
        """A clip of SAM's voice starts to play now."""
        self._tell(lambda animator: animator.speak(clip))

    def silent(self, *, complete: bool) -> None:
        """SAM's voice ended, or was cut off if not `complete`."""
        self._tell(lambda animator: animator.be_quiet() if complete else animator.interrupt())

    def _tell(self, what: Callable[[Animator], None]) -> None:
        window, animator = self._window, self._animator
        if window is None or animator is None or not window.is_open:
            return
        try:
            what(animator)
        except Exception as exc:  # A face is never worth losing an answer.
            logger.warning("The avatar missed something (%s).", type(exc).__name__)
        window.wake()
