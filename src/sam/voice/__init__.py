"""Offline voice: push-to-talk input, speech output, and optional wake-word standby."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

from sam.voice.activation import ActivationController, ActivationState
from sam.voice.audio import Microphone, Speaker
from sam.voice.errors import VoiceInputError
from sam.voice.interfaces import SpokenAnswer, TextToSpeech, Transcript
from sam.voice.manager import VoiceManager
from sam.voice.phrases import phrases_from_config
from sam.voice.standby import StandbySession, StandbySettings
from sam.voice.stt import FasterWhisperStt
from sam.voice.tts import KokoroTts, PiperTts
from sam.voice.wake import WAKE_RATE, SherpaWakeDetector

__all__ = ["VoiceManager", "create_standby", "create_voice_manager"]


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
        speaker=Speaker(
            device=config.get("output_device"), volume=float(tts.get("volume", 1.0))
        ),
    )


def create_standby(
    config: dict[str, Any],
    models_dir: Path,
    manager: VoiceManager,
    *,
    reply: Callable[[Transcript], str | SpokenAnswer | None],
    on_change: Callable[[ActivationState], None],
    on_problem: Callable[[str], None],
    guard: Callable[[], AbstractContextManager[object]] = nullcontext,
    follow_up_s: float = 0.0,
    barge_in: str = "off",
    is_unfinished: Callable[[str], bool] = lambda _text: False,
    on_pause: Callable[[], None] = lambda: None,
) -> StandbySession:
    """Build a standby session from the validated `voice` config. Opens and loads nothing."""
    if int(config.get("sample_rate", WAKE_RATE)) != WAKE_RATE:
        raise VoiceInputError(f"Wake word needs voice.sample_rate to be {WAKE_RATE}.")
    wake = config.get("wake", {})
    language = str(config.get("stt", {}).get("language", "auto"))
    return StandbySession(
        manager,
        SherpaWakeDetector(models_dir / "wake", phrases_from_config(wake.get("phrases", {}))),
        ActivationController(
            cooldown_s=float(wake.get("cooldown_seconds", 1.0)), on_change=on_change
        ),
        StandbySettings(
            sample_rate=WAKE_RATE,
            start_timeout_s=float(wake.get("start_timeout_seconds", 5.0)),
            end_silence_s=float(wake.get("end_silence_seconds", 1.2)),
            max_command_s=float(wake.get("max_command_seconds", 20.0)),
            return_to_standby=bool(wake.get("return_to_standby", True)),
            language=None if language == "auto" else language,
            follow_up_s=follow_up_s,
            barge_in=barge_in,
            speak=bool(wake.get("speak_reply", True)),
        ),
        reply=reply,
        on_problem=on_problem,
        guard=guard,
        is_unfinished=is_unfinished,
        on_pause=on_pause,
    )
