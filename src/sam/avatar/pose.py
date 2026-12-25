"""The controls of a face. A pose is a value for each of them at one moment."""

from __future__ import annotations

from collections.abc import Mapping

# Control -> lowest and highest value. 0 is always the resting position.
CONTROLS: dict[str, tuple[float, float]] = {
    # Eyes. The gaze is seen from the user's side: 1 is right and down.
    "blink": (0.0, 1.0),
    "eye_smile": (0.0, 1.0),
    "eye_wide": (0.0, 1.0),
    "gaze_x": (-1.0, 1.0),
    "gaze_y": (-1.0, 1.0),
    # Eyebrows
    "brow_up": (0.0, 1.0),
    "brow_sad": (0.0, 1.0),
    "brow_down": (0.0, 1.0),
    # Mouth
    "smile": (0.0, 1.0),
    "frown": (0.0, 1.0),
    "mouth_open": (0.0, 1.0),
    "mouth_wide": (0.0, 1.0),
    "mouth_round": (0.0, 1.0),
    # The rest of the figure
    "blush": (0.0, 1.0),
    "turn": (-1.0, 1.0),
    "tilt": (-1.0, 1.0),
    "nod": (-1.0, 1.0),
    "breath": (0.0, 1.0),
    "sway": (-1.0, 1.0),
    # Small signs next to the face
    "sign_microphone": (0.0, 1.0),
    "sign_listening": (0.0, 1.0),
    "sign_thinking": (0.0, 1.0),
    "sign_muted": (0.0, 1.0),
    "sign_error": (0.0, 1.0),
    "sign_looking": (0.0, 1.0),
}

Pose = Mapping[str, float]


def limited(pose: Pose) -> dict[str, float]:
    """Return the pose with every value inside its range."""
    return {
        name: min(high, max(low, pose.get(name, 0.0))) for name, (low, high) in CONTROLS.items()
    }
