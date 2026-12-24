"""Score SAM's real wake-word detector on the synthetic set from wake_testset.py.

    python tools/wake_benchmark.py --set data/wake_test [--split test] [--no-pause-rule]

It reports hits and false wake-ups for each phrase under several sound conditions. The voices,
rooms, and noises are synthetic, so real voices and rooms will give different numbers.

The detector is never reset between clips and hears silences of random length. An earlier
version reset it for every clip and so missed that it went deaf after a few seconds.
"""

from __future__ import annotations

import argparse
import json
import time
import wave
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from sam.voice import wake
from sam.voice.interfaces import AudioClip
from sam.voice.phrases import BUILTIN_PHRASES, phrases_from_config
from sam.voice.stt import _samples
from sam.voice.wake import WAKE_RATE, SherpaWakeDetector

CHUNK = WAKE_RATE // 10
CONDITIONS = ("quiet", "fan", "loud fan", "music", "keyboard", "other talk", "far away")
FALSE_CONDITIONS = ("quiet", "fan")
SET_NAME = {"sunooo": "suno"}
LEAD_S, TAIL_S = (0.6, 6.0), 0.8


def _level(x: Any) -> float:
    loud = x[np.abs(x) > 0.02]
    return float(np.sqrt(np.mean(loud * loud))) if len(loud) else 0.05


def _noise(kind: str, size: int, rng: Any, talk: Any) -> Any:
    t = np.arange(size) / WAKE_RATE
    if kind == "music":  # Changing chords with a beat.
        out = np.zeros(size)
        for i, root in enumerate((220, 262, 196, 247)):
            on = (t // 0.5).astype(int) % 4 == i
            chord = sum(np.sin(2 * np.pi * root * k * t) / k for k in (1, 1.26, 1.5, 2, 3))
            out += on * chord * np.exp(-3 * (t % 0.5))
        return out
    if kind == "keyboard":  # Short clicks at uneven times.
        out = np.zeros(size)
        for at in np.cumsum(rng.uniform(0.08, 0.35, size)):
            start = int(at * WAKE_RATE)
            if start + 400 >= size:
                return out
            out[start : start + 400] += rng.normal(size=400) * np.exp(-np.arange(400) / 60)
        return out
    if kind == "talk":
        return np.resize(np.roll(talk, int(rng.integers(len(talk)))), size)
    rumble = np.cumsum(rng.normal(size=size))
    return rumble - np.convolve(rumble, np.ones(400) / 400, "same")


def condition(name: str, x: Any, rng: Any, talk: Any) -> Any:
    """Apply one sound condition; the number is how far the noise is below the voice."""
    kind, below_db = {
        "fan": ("fan", 10),
        "loud fan": ("fan", 0),
        "music": ("music", 10),
        "keyboard": ("keyboard", 10),
        "other talk": ("talk", 10),
        "far away": ("fan", 15),
    }.get(name, ("", 0))
    if name == "far away":  # A simple echo and a much lower level.
        echo = rng.normal(size=4000) * np.exp(-np.arange(4000) / 900) * 0.08
        echo[0] = 1.0
        x = np.convolve(x, echo)[: len(x)] * 0.15
    if kind:
        noise = _noise(kind, len(x), rng, talk)
        scale = np.sqrt(np.mean(noise * noise)) or 1.0
        level = _level(x / 0.15) * 0.15 if name == "far away" else _level(x)
        x = x + noise / scale * level * 10 ** (-below_db / 20)
    return np.clip(x, -1, 1)


def load(folder: Path, split: str) -> list[tuple[dict[str, Any], Any]]:
    found = []
    for manifest in sorted(folder.glob("manifest_*.json")):
        for row in json.loads(manifest.read_text(encoding="utf-8")):
            if row["split"] == split:
                with wave.open(str(folder / row["file"]), "rb") as f:
                    clip = AudioClip(f.readframes(f.getnframes()), f.getframerate())
                found.append((row, _samples(clip)))
    return found


def job(task: tuple[Any, ...]) -> dict[str, Any]:
    folder, models, split, phrase_id, name, threshold, pause = task
    phrase = replace(BUILTIN_PHRASES[phrase_id], enabled=True)
    if threshold is not None:
        phrase = replace(phrase, threshold=threshold)
    if not pause:
        wake._paused_before = lambda *_: True
    detector = SherpaWakeDetector(models, [phrase])
    detector.load()
    rng = np.random.default_rng(7)
    clips = load(folder, split)
    talk = np.concatenate([x for row, x in clips if row["kind"] == "talk"][:20])
    own = {SET_NAME.get(phrase_id, phrase_id)}
    related = own | ({"hey_samriddhi"} if phrase_id == "samriddhi" else set())
    result = {"phrase": phrase_id, "condition": name, "hits": 0, "calls": 0}
    false = {"talk": 0, "similar": 0, "everyday": 0, "other": 0}
    heard_s, delays, busy = 0.0, [], 0.0
    for row, x in clips:
        is_call = row["kind"] == "phrase" and row["phrase"] in own
        if not is_call and (
            name not in FALSE_CONDITIONS or (row["kind"] == "phrase" and row["phrase"] in related)
        ):
            continue
        lead_s = float(rng.uniform(*LEAD_S))
        loud = np.flatnonzero(np.abs(x) > 0.02)
        end_s = lead_s + (loud[-1] / WAKE_RATE if len(loud) else 0)
        x = np.pad(x, (int(lead_s * WAKE_RATE), int(TAIL_S * WAKE_RATE)))
        pcm = (condition(name, x, rng, talk) * 32767).astype("<i2")
        found = []
        started = time.perf_counter()
        for at in range(0, len(pcm), CHUNK):
            if detector.process(pcm[at : at + CHUNK].tobytes()):
                found.append((at + CHUNK) / WAKE_RATE)
        busy += time.perf_counter() - started
        heard_s += len(pcm) / WAKE_RATE
        if is_call:
            result["calls"] += 1
            result["hits"] += bool(found)
            delays += [found[0] - end_s] if found else []
        else:
            false["other" if row["kind"] == "phrase" else row["kind"]] += len(found)
    result["false"] = false if name in FALSE_CONDITIONS else None
    result["minutes"] = round(heard_s / 60, 1)
    result["delay_s"] = [round(float(q), 2) for q in np.quantile(delays or [0], (0.5, 0.95))]
    result["cpu_share"] = round(busy / heard_s, 4)
    return result


def stream(path: Path, models: Path) -> None:
    """Count wake-ups of the default phrases in one long recording without any calls."""
    with wave.open(str(path), "rb") as f:
        x = _samples(AudioClip(f.readframes(f.getnframes()), f.getframerate()))
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    detector = SherpaWakeDetector(models, phrases_from_config({}))
    detector.load()
    found = []
    for at in range(0, len(pcm), CHUNK):
        phrase = detector.process(pcm[at : at + CHUNK].tobytes())
        if phrase:
            found.append((phrase, round(at / WAKE_RATE)))
    hours = len(pcm) / WAKE_RATE / 3600
    print(f"{len(found)} wake-ups in {hours:.2f} h = {len(found) / hours:.1f} per hour: {found}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--set", type=Path, help="Folder made by wake_testset.py.")
    source.add_argument("--stream", type=Path, help="A long WAV in which nobody calls SAM.")
    parser.add_argument("--models", type=Path, default=Path("data/models/voice/wake"))
    parser.add_argument("--split", choices=("tune", "test"), default="tune")
    parser.add_argument("--phrases", nargs="+", default=list(BUILTIN_PHRASES))
    parser.add_argument("--conditions", nargs="+", default=list(CONDITIONS))
    parser.add_argument("--thresholds", nargs="+", type=float, default=[None])
    parser.add_argument("--no-pause-rule", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.stream:
        stream(args.stream, args.models)
        return 0
    tasks = [
        (args.set, args.models, args.split, phrase, name, threshold, not args.no_pause_rule)
        for phrase in args.phrases
        for threshold in args.thresholds
        for name in args.conditions
    ]
    with ProcessPoolExecutor(args.workers) as pool:
        for task, r in zip(tasks, pool.map(job, tasks), strict=True):
            limit = "" if task[5] is None else f" threshold {task[5]}"
            print(
                f"{r['phrase']:14}{r['condition']:11}{limit} heard {r['hits']}/{r['calls']}"
                f"  false {r['false']} in {r['minutes']} min"
                f"  delay {r['delay_s']} s  cpu {r['cpu_share']}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
