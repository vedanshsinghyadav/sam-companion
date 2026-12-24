"""The real window and the real drawing system. The windows are never shown."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from sam.avatar import window as window_module
from sam.avatar.animator import AnimationSettings, Animator
from sam.avatar.avatar import Avatar, AvatarSettings, settings_from_config
from sam.avatar.character import BUILT_IN_DIR, load_character, parse_character
from sam.avatar.errors import AvatarError
from sam.avatar.expressions import AvatarState, Expression
from sam.avatar.gdiplus import Painter
from sam.avatar.pose import limited
from sam.avatar.window import AvatarWindow, Placement, fitted
from sam.core.config import DEFAULT_CONFIG
from sam.voice.activation import ActivationState
from sam.voice.interfaces import AudioClip

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the avatar needs Windows")

CHARACTER = load_character(BUILT_IN_DIR / "samriddhi")


def _until(done: Callable[[], bool], seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while not done():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


@contextmanager
def _open(placement: Placement | None = None) -> Iterator[AvatarWindow]:
    window = AvatarWindow(
        CHARACTER, Animator(AnimationSettings()), placement or Placement(), hidden=True
    )
    window.open()
    try:
        yield window
    finally:
        window.close()


def _avatar(name: str = "samriddhi", tmp: Path = Path("none")) -> Avatar:
    return Avatar(AvatarSettings(name, tmp, Placement(), AnimationSettings()), hidden=True)


def _handles() -> tuple[int, int]:
    """Drawing objects and window objects of this process, counted by Windows."""
    count = ctypes.WinDLL("user32").GetGuiResources
    return count(ctypes.c_void_p(-1), 0), count(ctypes.c_void_p(-1), 1)


# Drawing


def test_the_picture_is_see_through_beside_the_figure() -> None:
    painter = Painter(CHARACTER, 200)
    try:
        painter.draw(limited({}))
        pixels = painter.pixels()
        assert len(pixels) == painter.width * painter.height * 4
        middle = (100 * painter.width + painter.width // 2) * 4
        assert pixels[3] == 0 and pixels[middle + 3] == 255
        assert any(0 < alpha < 255 for alpha in pixels[3::4]), "soft edges"
        assert all(max(pixels[i : i + 3]) <= pixels[i + 3] for i in range(0, len(pixels), 4 * 37))
        painter.draw(limited({"smile": 1.0}))
        assert painter.pixels() != pixels
        painter.draw(limited({}))
        assert painter.pixels() == pixels, "the same pose always looks the same"
    finally:
        painter.close()
        painter.close()
    with pytest.raises(AvatarError):
        painter.draw(limited({}))
    with pytest.raises(AvatarError):
        painter.pixels()


def test_groups_gradients_and_clips_are_drawn_where_they_belong() -> None:
    square = "M 40 40 L 60 40 L 60 60 L 40 60 Z"
    character = parse_character(
        {"format": 1, "title": "T", "author": "T", "licence": "T", "size": [100, 100],
         "groups": {"a": {"move": {"gaze_x": [20, 0]}}},
         "shapes": [{"id": "hole", "path": square},
                    {"path": "M 0 0 L 100 0 L 100 100 L 0 100 Z", "fill": "#ff0000",
                     "clip": "hole"},
                    {"path": square, "group": "a", "fill": "#00ff00", "opacity": "blush"}]},
        name="t",
    )  # fmt: skip
    painter = Painter(character, 100)

    def at(x: int, y: int) -> tuple[int, ...]:
        start = (y * painter.width + x) * 4
        return tuple(painter.pixels()[start : start + 4])

    try:
        painter.draw(limited({}))
        assert at(50, 50) == (0, 0, 255, 255) and at(70, 50) == (0, 0, 0, 0)
        painter.draw(limited({"blush": 1.0, "gaze_x": 1.0}))
        assert at(70, 50) == (0, 255, 0, 255) and at(50, 50) == (0, 0, 255, 255)
        painter.draw(limited({"blush": 0.5, "gaze_x": 1.0}))
        assert at(70, 50)[1] == pytest.approx(128, abs=2) == at(70, 50)[3]
    finally:
        painter.close()


# Window


def test_open_draw_and_close() -> None:
    with _open() as window:
        assert window.is_open and window.error is None
        assert _until(lambda: window.pictures > 3)
    assert not window.is_open
    window.close()
    window.wake()
    with pytest.raises(AvatarError, match="before"):
        window.open()


def test_opening_and_closing_many_times_leaves_nothing_behind() -> None:
    with _open():
        pass
    threads, before = threading.active_count(), _handles()
    for _ in range(25):
        with _open() as window:
            window._user.PostMessageW(window._handle, 0x020A, 120 << 16, 0)  # A new size.
    after = _handles()
    assert threading.active_count() == threads
    assert after[0] <= before[0] + 3 and after[1] <= before[1] + 3


def test_the_wheel_resizes_and_keeps_the_shape() -> None:
    with _open(Placement(height=300)) as window:
        send = window._user.PostMessageW
        shape = window._painter.width / window._painter.height
        send(window._handle, 0x020A, 120 << 16, 0)
        assert _until(lambda: window.placement.height == 330)
        assert window._painter.width / window._painter.height == pytest.approx(shape, abs=0.01)
        for _ in range(40):
            send(window._handle, 0x020A, 120 << 16, 0)
        assert _until(lambda: window.placement.height == window_module.MAX_HEIGHT)
        for _ in range(60):
            send(window._handle, 0x020A, (-120 & 0xFFFF) << 16, 0)
        assert _until(lambda: window.placement.height == window_module.MIN_HEIGHT)
        assert window.error is None


def test_a_place_outside_every_screen_is_corrected() -> None:
    with _open(Placement(position=(90_000, 90_000))) as window:
        x, y = window.placement.position or (0, 0)
        assert x < 50_000 and y < 50_000


def test_fitted() -> None:
    area = (0, 0, 1000, 800)
    assert fitted(10, 20, 100, 100, area) == (10, 20)
    assert fitted(-50, 790, 100, 100, area) == (0, 700)
    assert fitted(5, 5, 2000, 2000, area) == (0, 0), "too large: the top left stays visible"


def test_minimized_means_no_pictures() -> None:
    with _open() as window:
        window._user.PostMessageW(window._handle, 0x0005, 1, 0)  # What Windows sends.
        assert _until(lambda: window._minimized)
        time.sleep(0.1)
        drawn = window.pictures
        time.sleep(0.4)
        window.wake()
        time.sleep(0.1)
        assert window.pictures == drawn
        window._user.PostMessageW(window._handle, 0x0005, 0, 0)
        assert _until(lambda: window.pictures > drawn)


def test_the_window_takes_no_focus_and_can_be_dragged() -> None:
    with _open() as window:
        assert window._react(0x0021, 0, 0) == 3
        assert window._react(0x0084, 0, 0) == 2


@pytest.mark.parametrize("switch", ["always_on_top", "click_through"])
def test_window_switches(switch: str) -> None:
    flag = {"always_on_top": 0x8, "click_through": 0x20}[switch]
    for on in (True, False):
        with _open(Placement(**{switch: on})) as window:
            style = ctypes.WinDLL("user32").GetWindowLongW(ctypes.c_void_p(window._handle), -20)
            assert bool(style & flag) is on


def test_a_drawing_fault_ends_the_window_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    with _open() as window:
        def broken(_pose: object) -> None:
            raise RuntimeError("PRIVATE_DETAIL")

        monkeypatch.setattr(window._painter, "draw", broken)
        window.wake()
        assert _until(lambda: not window.is_open)
        assert window.error == "The avatar stopped (RuntimeError)."


def test_a_window_that_cannot_open_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object) -> None:
        raise AvatarError("There is no memory for the picture.")

    monkeypatch.setattr(window_module, "Painter", broken)
    avatar = _avatar()
    with pytest.raises(AvatarError, match="memory"):
        avatar.open()
    assert not avatar.is_open
    monkeypatch.undo()
    avatar.open()
    assert avatar.is_open, "it can be tried again"
    avatar.close()


# The avatar as SAM uses it


def test_a_closed_avatar_ignores_everything() -> None:
    avatar = _avatar()
    avatar.show_activation(ActivationState.LISTENING)
    avatar.feel(Expression.SAD)
    avatar.speaking(AudioClip(b"", 16_000))
    avatar.silent(complete=False)
    avatar.close()
    assert not avatar.is_open and avatar.problem is None and avatar.animator is None


def test_every_voice_state_has_a_face() -> None:
    avatar = _avatar()
    avatar.open()
    try:
        for state in ActivationState:
            avatar.show_activation(state)
            assert avatar.animator is not None
        avatar.show_activation(ActivationState.INTERRUPTIBLE)
        assert avatar.animator.state is AvatarState.SPEAKING
        avatar.silent(complete=True)
        assert avatar.animator.state is AvatarState.SPEAKING
        avatar.silent(complete=False)
        assert avatar.animator.state is AvatarState.INTERRUPTED
    finally:
        avatar.close()


def test_a_fault_in_the_face_does_not_reach_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    avatar = _avatar()
    avatar.open()
    try:
        def broken(_expression: object) -> None:
            raise RuntimeError

        monkeypatch.setattr(avatar.animator, "feel", broken)
        avatar.feel(Expression.SAD)
        assert avatar.is_open
    finally:
        avatar.close()


def test_the_user_may_close_the_window_and_open_it_again() -> None:
    avatar = _avatar()
    avatar.open()
    avatar.open()
    window = avatar._window
    assert window is not None
    window._choose(5)  # "Close the avatar" in the menu.
    assert _until(lambda: not avatar.is_open)
    avatar.feel(Expression.HAPPY)
    avatar.toggle()
    assert avatar.is_open and avatar._window is not window
    avatar.close()


def test_an_unknown_or_damaged_character_is_reported(tmp_path: Path) -> None:
    with pytest.raises(AvatarError, match="no character"):
        _avatar("nobody", tmp_path).open()
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "character.json").write_text("{", encoding="utf-8")
    with pytest.raises(AvatarError, match="JSON"):
        _avatar("broken", tmp_path).open()


@pytest.mark.parametrize(
    ("mode", "performance", "saver"),
    [("normal", "auto", False), ("eco", "auto", True), ("low_resource", "auto", True),
     ("eco", "smooth", False), ("normal", "saver", True)],
)  # fmt: skip
def test_performance_follows_the_resource_mode(mode: str, performance: str, saver: bool) -> None:
    config = DEFAULT_CONFIG | {
        "modes": DEFAULT_CONFIG["modes"] | {"resource_mode": mode},
        "avatar": DEFAULT_CONFIG["avatar"] | {"performance": performance, "position": [3, 4]},
    }
    settings = settings_from_config(config, Path("x"))
    assert settings.animation.saver is saver
    assert settings.placement.position == (3, 4)
    assert settings_from_config({}, Path("x")).placement == Placement()


# What the mouse and Windows do to the window


@pytest.fixture()
def real_pixels() -> Iterator[None]:
    """Undo the scale setting that a test makes for this thread."""
    change = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
    change.restype, change.argtypes = ctypes.c_void_p, (ctypes.c_void_p,)
    before = change(-4)
    yield
    change(before)


@pytest.mark.usefixtures("real_pixels")
def test_a_drag_is_remembered_and_never_ends_beside_the_screen() -> None:
    with _open() as window:
        user, handle = window._user, window._handle
        left, top, right, bottom = window._work_area(None)
        for wanted, expected in (((left + 40, top + 30), (left + 40, top + 30)),
                                 ((right - 5, bottom - 5), None)):  # fmt: skip
            user.PostMessageW(handle, 0x0231, 0, 0)
            user.SetWindowPos(handle, None, *wanted, 0, 0, 0x4 | 0x1 | 0x10)
            before = window.pictures
            assert _until(lambda n=before: window.pictures > n), "it stays alive meanwhile"
            user.PostMessageW(handle, 0x0232, 0, 0)
            assert _until(lambda: window.placement.position is not None)
            if expected:
                assert _until(lambda e=expected: window.placement.position == e)
            else:
                assert _until(lambda: window.placement.position[0] > left + 40)
                x, y = window.placement.position
                rect = window._rect()
                assert rect.right <= right and rect.bottom <= bottom
                assert (rect.left, rect.top) == (x, y)


def test_every_menu_entry() -> None:
    with _open(Placement(height=300)) as window:
        user = window._user
        chosen: list[int] = []
        user.SetForegroundWindow = lambda _handle: 1  # The test must not take the focus.
        user.TrackPopupMenu = lambda *_args: chosen.pop()

        def choose(item: int) -> None:
            chosen.append(item)
            user.PostMessageW(window._handle, 0x00A5, 2, 0)  # The right mouse button.
            assert _until(lambda: not chosen)

        choose(0)  # Escape.
        choose(3)
        assert _until(lambda: window.placement.height == 363)
        choose(4)
        assert _until(lambda: window.placement.height == 300)
        style = ctypes.WinDLL("user32").GetWindowLongW
        for on in (False, True):
            choose(2)
            assert _until(
                lambda on=on: bool(style(ctypes.c_void_p(window._handle), -20) & 0x8) is on
            )
            assert window.placement.always_on_top is on
        choose(5)
        assert _until(lambda: not window.is_open)
        assert window.error is None


@pytest.mark.parametrize("message", [0x007E, 0x02E0])
def test_a_changed_screen_draws_again(message: int) -> None:
    with _open() as window:
        drawn = window.pictures
        window._user.PostMessageW(window._handle, message, 0, 0)
        assert _until(lambda: window.pictures > drawn + 1)
        assert window.placement.height == 360 and window.error is None


def test_a_fault_while_handling_a_message_ends_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _open() as window:
        def broken(*_args: object) -> None:
            raise OSError("PRIVATE_DETAIL")

        monkeypatch.setattr(window, "_resize", broken)
        window._user.PostMessageW(window._handle, 0x020A, 120 << 16, 0)
        assert _until(lambda: not window.is_open)
        assert window.error == "The avatar stopped (OSError)."
