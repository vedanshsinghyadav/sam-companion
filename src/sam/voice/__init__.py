"""SAM V4 voice foundation: explicit push-to-talk input and offline speech output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sam.voice.audio import Microphone, Speaker
from sam.voice.interfaces import TextToSpeech
from sam.voice.manager import VoiceManager
from sam.voice.stt import FasterWhisperStt
from sam.voice.tts import KokoroTts, PiperTts

__all__ = ["VoiceManager", "create_voice_manager"]


def create_voice_manager(config: dict[str, Any], models_dir: Path) -> VoiceManager:
    """Build a manager from the validated `voice` config. Opens and loads nothing."""
    stt = config.get("stt", {})
    tts = config.get("tts", {})
    voice = str(tts.get("voice", "hf_alpha"))
    speed = float(tts.get("speed", 1.0))
    speech: TextToSpeech
    if tts.get("backend", "kokoro") == "piper":
        speech = PiperTts(models_dir / "tts", voice=voice, speed=speed)
    else:
        speech = KokoroTts(models_dir / "tts", voice=voice, speed=speed)
    return VoiceManager(
        stt=FasterWhisperStt(
            models_dir / "stt",
            model=str(stt.get("model", "small")),
            device=str(stt.get("device", "cpu")),
            compute_type=str(stt.get("compute_type", "int8")),
        ),
        tts=speech,
        microphone=Microphone(
            device=config.get("input_device"),
            sample_rate=int(config.get("sample_rate", 16_000)),
            max_seconds=float(config.get("max_record_seconds", 60)),
        ),
        speaker=Speaker(device=config.get("output_device")),
    )
