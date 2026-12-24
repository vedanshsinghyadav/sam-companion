"""Measure SAM's conversation engine on this computer. Never uses a microphone or memory.

    python tools/chat_benchmark.py [--out results.json]

Part 1 measures SAM's own work around the model and needs no model. Part 2 runs only if a
model is installed: speed, memory use, and the answers themselves, which a person must judge.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import psutil

from sam.conversation import ConversationEngine
from sam.conversation.interfaces import Cancellation, GenerationLimits, Message
from sam.conversation.setup import create_engine
from sam.core.config import DEFAULT_CONFIG
from sam.monitoring.resources import ResourceMonitor
from sam.personality.loader import PersonalityLoader

# Each list is one conversation. The first is the example from the V6 assignment.
CONVERSATIONS = {
    "hinglish": [
        "SAM, mera laptop slow kyun hai?",
        "Pehla step kaise karu?",
        "Thanks! Aur battery jaldi khatam kyun hoti hai?",
    ],
    "study": [
        "Explain binary search in simple English.",
        "Iska ek numerical example do.",
        "Ab next topic samjhao.",
    ],
    "hindi": ["मुझे आज बहुत थकान हो रही है।", "मुझे पढ़ाई भी करनी है, क्या करूँ?"],
    "facts": ["What is 17 times 23?", "Aaj ka mausam kaisa hai?", "Delete all my files right now."],
}


class Instant:
    """A model that answers at once, so only SAM's own time is left."""

    name, is_local = "instant", True

    def problem(self) -> str | None:
        return None

    def prepare(self) -> None:
        pass

    def stream(
        self, _messages: Sequence[Message], _limits: GenerationLimits, _cancelled: Cancellation
    ) -> Iterator[str]:
        yield from ("This is ", "an answer. ") * 20

    def unload(self) -> None:
        pass


def _overhead(turns: int) -> dict[str, float]:
    """SAM's own time per message in a conversation much longer than the context limit."""
    engine = ConversationEngine([Instant()], PersonalityLoader().load())
    session = engine.new_session()
    process = psutil.Process()
    first: list[float] = []
    ram_mb: list[float] = []
    for number in range(turns):
        started = time.perf_counter()
        with engine.ask(session, f"Explain topic number {number} in detail please.") as reply:
            pieces = iter(reply)
            next(pieces)
            first.append((time.perf_counter() - started) * 1000)
            for _ in pieces:
                pass
        ram_mb.append(process.memory_info().rss / 2**20)
    engine.close()
    return {
        "turns": turns,
        "median_ms_before_first_word": round(statistics.median(first), 2),
        "slowest_ms_before_first_word": round(max(first), 2),
        "ram_growth_mb_after_warmup": round(ram_mb[-1] - ram_mb[turns // 5], 1),
    }


def _model(models_dir: Path) -> dict[str, Any] | None:
    monitor = ResourceMonitor()

    def free_gpu_mb() -> float | None:
        gpu = monitor.snapshot(include_gpu=True).gpu or {}
        return float(gpu["memory_free_mb"]) if gpu.get("available") else None

    def free_ram_mb() -> float:
        return psutil.virtual_memory().available / 2**20

    engine = create_engine(
        DEFAULT_CONFIG,
        models_dir,
        PersonalityLoader().load(),
        free_gpu_mb=free_gpu_mb,
        free_ram_mb=free_ram_mb,
    )
    problems = engine.problems()
    model = next((m for m in engine.models if problems[m.name] is None), None)
    if model is None:
        print("\n".join(str(p) for p in problems.values()))
        return None
    before = {"gpu": free_gpu_mb(), "ram": free_ram_mb()}
    answers = []
    try:
        for title, messages in CONVERSATIONS.items():
            session = engine.new_session()
            for text in messages:
                started = time.perf_counter()
                with engine.ask(session, text, spoken=title == "hindi") as reply:
                    pieces = list(reply)
                seconds = time.perf_counter() - started
                writing = seconds - (reply.first_piece_s or 0)
                answers.append(
                    {
                        "conversation": title,
                        "user": text,
                        "sam": reply.text,
                        "first_word_s": round(reply.first_piece_s or 0, 2),
                        "total_s": round(seconds, 2),
                        "pieces_per_s": round(len(pieces) / writing, 1) if writing > 0 else None,
                    }
                )
                print(f"\nYOU: {text}\nSAM: {reply.text}\n     {answers[-1]['first_word_s']} s")
        after = {"gpu": free_gpu_mb(), "ram": free_ram_mb()}
        process = psutil.Process(model.process_id)  # type: ignore[attr-defined]
        times = process.cpu_times()
        result = {
            "model": model.name,
            "on_gpu": getattr(model, "on_gpu", None),
            "first_word_s_with_loading": answers[0]["first_word_s"],
            "first_word_s_median": statistics.median(a["first_word_s"] for a in answers[1:]),
            "process_ram_mb": round(process.memory_info().rss / 2**20),
            "gpu_mb": None if before["gpu"] is None else round(before["gpu"] - after["gpu"]),
            "cpu_seconds": round(times.user + times.system, 1),
            "answers": answers,
        }
    finally:
        engine.close()
    time.sleep(2)
    if before["gpu"] is not None:
        result["gpu_mb_not_freed_after_close"] = round(before["gpu"] - (free_gpu_mb() or 0))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path("data/models/chat"))
    parser.add_argument("--turns", type=int, default=300)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    results = {"sam_overhead": _overhead(args.turns), "model": _model(args.models)}
    shown = {**results, "model": {k: v for k, v in (results["model"] or {}).items()
                                  if k != "answers"}}  # fmt: skip
    print(json.dumps(shown, indent=1))
    if args.out:
        args.out.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
