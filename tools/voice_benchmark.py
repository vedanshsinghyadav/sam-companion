"""Reproducible V4 voice benchmark. Uses local models only; never opens a microphone.

    python tools/voice_benchmark.py --out results.json [--wav-dir DIR] [--samples DIR]

Each model runs in its own process so memory figures do not mix. `--wav-dir` saves the
generated speech for listening. `--samples` adds real recordings: `hi_1.wav` with the
spoken sentence in `hi_1.txt`; the name prefix (`hi`, `en`, `mix`) sets the group.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from pathlib import Path
from typing import Any

import psutil

from sam.voice.interfaces import AudioClip
from sam.voice.stt import FasterWhisperStt
from sam.voice.tts import KokoroTts, PiperTts

SENTENCES = {
    "hi_1": "नमस्ते, आज मौसम बहुत अच्छा है और मैं बाहर घूमने जाना चाहता हूँ।",
    "hi_2": "मुझे कल सुबह सात बजे एक ज़रूरी मीटिंग के लिए जगा देना।",
    "en_1": "Good morning, please open my project and show me the latest changes.",
    "en_2": "Remind me to submit the assignment before Friday evening.",
    "mix_1": "मुझे आज अपना project complete करना है और फिर report submit करनी है।",
    "mix_2": "Meeting के बाद मुझे file share कर देना please।",
}
LONG_TEXT = (
    "आज सुबह से बहुत तेज़ बारिश हो रही है। The train to Delhi leaves at half past six. "
    "मेरे भाई ने कल एक नई किताब खरीदी थी। I would like to learn how to cook dinner. "
    "दादी ने हमें पुराने गाँव की कहानी सुनाई। Please turn off the lights before you sleep. "
    "कल शाम को हम सब बाज़ार जाएँगे। My sister plays the guitar every weekend. "
    "रसोई में गरम चाय और बिस्कुट रखे हैं। The library is closed on public holidays. "
    "बच्चे मैदान में क्रिकेट खेल रहे हैं। We watched an old movie last night."
)
PAUSE_S = 0.5  # People pause between sentences; generated clips do not.
TTS_MODELS = {
    "kokoro-alpha": lambda d: KokoroTts(d, voice="hf_alpha"),
    "kokoro-beta": lambda d: KokoroTts(d, voice="hf_beta"),
    "piper-priyamvada": lambda d: PiperTts(d),
}
STT_MODELS = ("base", "small")


def _rss_mb() -> float:
    return psutil.Process().memory_info().rss / 1e6


def _peak_mb() -> float:
    info = psutil.Process().memory_info()
    return getattr(info, "peak_wset", info.rss) / 1e6


def _write_wav(path: Path, clips: list[AudioClip]) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(clips[0].sample_rate)
        pause = bytes(int(PAUSE_S * clips[0].sample_rate) * 2)
        out.writeframes(pause.join(c.pcm for c in clips))


def _read_wav(path: Path) -> AudioClip:
    with wave.open(str(path), "rb") as src:
        if src.getnchannels() != 1 or src.getsampwidth() != 2:
            raise SystemExit(f"{path.name}: expected mono 16-bit WAV.")
        return AudioClip(src.readframes(src.getnframes()), src.getframerate())


def _words(text: str) -> list[str]:
    # Writers and Whisper often leave out the nukta dot (`ज़` or `ज`), so ignore it.
    text = unicodedata.normalize("NFKC", text).lower().replace("\u093c", "")
    return re.sub(r"[^\w\u0900-\u0963\u0966-\u097f\s]", " ", text).split()


def word_errors(expected: str, heard: str) -> tuple[int, int]:
    """Return `(errors, expected words)`. Spelling variants count as errors."""
    ref, hyp = _words(expected), _words(heard)
    row = list(range(len(hyp) + 1))
    for i, word in enumerate(ref, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(hyp, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
    return row[-1], len(ref)


def bench_tts(name: str, models: Path, wav_dir: Path) -> dict[str, Any]:
    engine = TTS_MODELS[name](models / "tts")
    before = _rss_mb()
    started = time.perf_counter()
    engine.load()
    report: dict[str, Any] = {
        "model": engine.model_name,
        "load_s": round(time.perf_counter() - started, 2),
        "load_ram_mb": round(_rss_mb() - before),
        "items": {},
    }
    for key, text in [*SENTENCES.items(), ("long", LONG_TEXT)]:
        started = time.perf_counter()
        first = 0.0
        clips = []
        for clip in engine.synthesize(text):
            first = first or time.perf_counter() - started
            clips.append(clip)
        took = time.perf_counter() - started
        audio = sum(c.duration_s for c in clips)
        report["items"][key] = {
            "first_audio_s": round(first, 2),
            "total_s": round(took, 2),
            "audio_s": round(audio, 2),
            "real_time_factor": round(took / audio, 3),
        }
        _write_wav(wav_dir / f"{name}__{key}.wav", clips)
    report["peak_ram_mb"] = round(_peak_mb())
    engine.unload()
    report["ram_after_unload_mb"] = round(_rss_mb())
    return report


def bench_stt(
    name: str, models: Path, wav_dir: Path, samples: Path | None, noise: float
) -> dict[str, Any]:
    import numpy as np

    engine = FasterWhisperStt(models / "stt", model=name)
    before = _rss_mb()
    started = time.perf_counter()
    engine.load()
    report: dict[str, Any] = {
        "model": engine.model_name,
        "load_s": round(time.perf_counter() - started, 2),
        "load_ram_mb": round(_rss_mb() - before),
        "items": {},
    }
    jobs = [
        (f"{tts}__{key}", _read_wav(wav_dir / f"{tts}__{key}.wav"), SENTENCES[key])
        for tts in TTS_MODELS
        for key in SENTENCES
    ]
    if samples is not None:
        jobs += [
            (f"voice__{p.stem}", _read_wav(p), p.with_suffix(".txt").read_text("utf-8").strip())
            for p in sorted(samples.glob("*.wav"))
        ]
    rng = np.random.default_rng(0)
    for key, clip, expected in jobs:
        # One synthetic voice is enough to show the effect of noise; real voices all count.
        noisy_too = key.startswith(("kokoro-alpha", "voice__"))
        for label in ("clean", "noisy") if noisy_too else ("clean",):
            if label == "noisy":
                pcm = np.frombuffer(clip.pcm, dtype="<i2").astype(np.float64)
                level = np.sqrt(np.mean(pcm**2)) * noise
                noisy = np.clip(pcm + rng.normal(0, level, len(pcm)), -32768, 32767)
                clip = AudioClip(noisy.astype("<i2").tobytes(), clip.sample_rate)
            result = engine.transcribe(clip)
            errors, words = word_errors(expected, result.text)
            report["items"][f"{key}__{label}"] = {
                "language": result.language,
                "errors": errors,
                "words": words,
                "took_s": result.elapsed_seconds,
                "audio_s": result.audio_seconds,
                "heard": result.text,
            }
    silence = AudioClip(bytes(3 * 32_000), 16_000)
    report["silence_heard"] = engine.transcribe(silence, language="hi").text
    hiss = rng.normal(0, 300, 3 * 16_000).astype("<i2").tobytes()
    report["hiss_heard"] = engine.transcribe(AudioClip(hiss, 16_000), language="hi").text
    long_clip = _read_wav(wav_dir / "kokoro-alpha__long.wav")
    long_result = engine.transcribe(long_clip)
    errors, words = word_errors(LONG_TEXT, long_result.text)
    report["long"] = {
        "audio_s": long_result.audio_seconds,
        "took_s": long_result.elapsed_seconds,
        "errors": errors,
        "words": words,
        "heard": long_result.text,
    }
    report["peak_ram_mb"] = round(_peak_mb())
    engine.unload()
    report["ram_after_unload_mb"] = round(_rss_mb())
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path("data/models/voice"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wav-dir", type=Path)
    parser.add_argument("--samples", type=Path)
    parser.add_argument("--noise", type=float, default=0.3, help="Noise level versus speech.")
    parser.add_argument("--only", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.only:
        kind, name = args.only.split(":")
        result = (
            bench_tts(name, args.models, args.wav_dir)
            if kind == "tts"
            else bench_stt(name, args.models, args.wav_dir, args.samples, args.noise)
        )
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        wav_dir = args.wav_dir or Path(tmp)
        wav_dir.mkdir(parents=True, exist_ok=True)
        results = {}
        for job in [f"tts:{n}" for n in TTS_MODELS] + [f"stt:{n}" for n in STT_MODELS]:
            part = Path(tmp) / "part.json"
            command = [sys.executable, __file__, "--only", job, "--out", str(part)]
            command += ["--models", str(args.models), "--wav-dir", str(wav_dir)]
            command += ["--noise", str(args.noise)]
            if args.samples:
                command += ["--samples", str(args.samples)]
            subprocess.run(command, check=True)  # noqa: S603 - fixed arguments, no shell
            results[job] = json.loads(part.read_text(encoding="utf-8"))
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
