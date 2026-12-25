"""One picture from the camera, after a typed yes.

The camera belongs to a helper process. It is on only while that process lives, and the process is
ended in every case: after the picture, on an error, on a stop, and when SAM ends.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from sam.pc_control.errors import CancelledError, PCControlError
from sam.vision.pictures import Picture, checked
from sam.vision.worker import Job, Worker, decoded, run_job

MAX_ON_S = 60.0
_OPEN_S = 20.0
_WARM_UP_S = 1.0  # A camera needs a moment to adjust to the light.


@dataclass(frozen=True, slots=True)
class Camera:
    id: str
    name: str

    @property
    def is_special(self) -> bool:
        """Infrared cameras see no colours, and virtual ones may show another device."""
        words = self.name.casefold().split()
        return "ir" in words or "infrared" in words or any("virtual" in w for w in words)


def list_cameras(job: Job = run_job) -> list[Camera]:
    """Ask Windows for the names. No camera is opened."""
    found = job({"job": "cameras"})[0].get("cameras") or []
    return [
        Camera(str(item["id"]), " ".join(str(item["name"]).split())[:100])
        for item in (found if isinstance(found, list) else [found])
        if isinstance(item, dict) and item.get("on") and item.get("id") and item.get("name")
    ]


def pick_camera(cameras: list[Camera], name: str = "") -> Camera:
    if not cameras:
        raise PCControlError("I found no camera.")
    wanted = name.casefold().strip()
    if not wanted:
        return next((c for c in cameras if not c.is_special), cameras[0])
    hits = [c for c in cameras if wanted in c.name.casefold()]
    if len(hits) != 1:
        raise PCControlError(f"Please name one of these: {', '.join(c.name for c in cameras)}.")
    return hits[0]


class CameraShot:
    """`wait` decides when the picture is taken. It returns False if the user stops instead."""

    def __init__(self, open_: Callable[..., Any] = Worker) -> None:
        self._open = open_

    def take(
        self,
        camera: Camera,
        *,
        on_change: Callable[[bool], None],
        is_cancelled: Callable[[], bool],
        wait: Callable[[Callable[[], bool]], bool] | None = None,
    ) -> Picture:
        job: Mapping[str, Any] = {"job": "camera", "id": camera.id}
        on_change(True)  # Before it opens, so that the sign is never late.
        try:
            with self._open(job, keep_open=True) as worker:
                worker.start()
                if not (worker.next_answer(_OPEN_S, is_cancelled) or {}).get("ready"):
                    raise PCControlError("The camera did not start.")
                end = time.monotonic() + MAX_ON_S

                def stop() -> bool:
                    return is_cancelled() or time.monotonic() > end

                if not (wait or _short_wait)(stop):
                    raise CancelledError("The camera is off. I took no picture.")
                worker.say("picture")
                answer = worker.next_answer(_OPEN_S, is_cancelled)
                if answer is None:
                    raise PCControlError("The camera was disconnected.")
                picture = checked(decoded(answer))
                # Leaving this block ends the process, which releases the camera in any case.
                with suppress(PCControlError):
                    worker.say("stop")
                    worker.next_answer(5, is_cancelled)
                return picture
        finally:
            on_change(False)


def _short_wait(stop: Callable[[], bool]) -> bool:
    end = time.monotonic() + _WARM_UP_S
    while time.monotonic() < end:
        if stop():
            return False
        time.sleep(0.05)
    return True
