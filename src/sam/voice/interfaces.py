"""Replaceable voice interfaces. Audio is plain PCM bytes, so no engine is needed here."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from sam.voice.errors import VoiceInputError

BYTES_PER_SAMPLE = 2


@dataclass(frozen=True, slots=True)
class AudioClip:
    """Mono 16-bit little-endian PCM held only in memory."""

    pcm: bytes = field(repr=False)
    sample_rate: int

    def __post_init__(self) -> None:
        if len(self.pcm) % BYTES_PER_SAMPLE:
            raise VoiceInputError("Audio data is not valid 16-bit PCM.")
        if not 8_000 <= self.sample_rate <= 192_000:
            raise VoiceInputError("Audio sample rate must be between 8000 and 192000 Hz.")

    @property
    def duration_s(self) -> float:
        return len(self.pcm) / BYTES_PER_SAMPLE / self.sample_rate


@dataclass(frozen=True, slots=True)
class Transcript:
    """Recognized speech plus details that are safe to show and log (except `text`)."""

    text: str = field(repr=False)
    language: str
    language_probability: float
    audio_seconds: float
    elapsed_seconds: float
    model: str

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """One microphone or speaker reported by the operating system."""

    name: str
    is_input: bool
    is_default: bool


@runtime_checkable
class AudioInput(Protocol):
    """Microphone capture. Nothing is captured before `start()` or after `stop()`."""

    @property
    def is_recording(self) -> bool: ...

    @property
    def is_full(self) -> bool: ...

    def start(self, *, rolling: bool = False) -> None:
        """Open the microphone. `rolling` keeps only the newest audio, for standby."""
        ...

    def read(self, timeout_s: float) -> bytes:
        """Wait for audio, then return it and forget it. Empty if none came or it is closed."""
        ...

    def check(self) -> None:
        """Raise `AudioDeviceError` if the microphone stopped delivering audio."""
        ...

    def stop(self) -> AudioClip: ...

    def cancel(self) -> None:
        """Release the microphone and drop anything captured. Always safe to call."""
        ...


@runtime_checkable
class AudioOutput(Protocol):
    """Speaker playback."""

    @property
    def is_playing(self) -> bool: ...

    def play(self, clip: AudioClip) -> None:
        """Start playing `clip` and return immediately."""
        ...

    def stop(self) -> None: ...


@runtime_checkable
class SpeechModel(Protocol):
    """Lifecycle shared by every speech engine."""

    model_name: str
    required_ram_mb: int

    @property
    def is_loaded(self) -> bool: ...

    def missing(self) -> list[str]:
        """Name missing packages and model files without loading anything."""
        ...

    def load(self) -> None: ...

    def unload(self) -> None: ...


@runtime_checkable
class SpeechToText(SpeechModel, Protocol):
    def transcribe(self, clip: AudioClip, *, language: str | None = None) -> Transcript:
        """Transcribe `clip`; `language=None` chooses between Hindi and English."""
        ...

    def find_speech(self, clip: AudioClip) -> list[tuple[float, float]]:
        """Return `(start, end)` seconds of speech in `clip`. Needs no loaded model."""
        ...


@runtime_checkable
class SpeechListener(Protocol):
    """Wants to know when SAM's voice can be heard, such as a face that moves its mouth."""

    def speaking(self, clip: AudioClip) -> None:
        """This clip starts to play now. Must return at once."""
        ...

    def silent(self, *, complete: bool) -> None:
        """The voice ended, or was cut off if not `complete`. Must return at once."""
        ...


class SpokenAnswer(Protocol):
    """An answer that may still be growing while its first sentences are spoken.

    It may also have `pace` (1.0 is normal) and `pause_s` (silence after each sentence).
    """

    def sentences(self) -> Iterator[str]:
        """Yield each sentence as soon as it is complete. Ends soon after `cancel()`."""
        ...

    def cancel(self) -> None:
        """Stop producing, from any thread."""
        ...

    def close(self, spoken: Sequence[str], *, complete: bool) -> None:
        """Always called once at the end, with the sentences whose speech was started."""
        ...


class MutingAnswer(str):
    """An answer to "mic off": the microphone stays closed while it is spoken, and after it."""

    __slots__ = ()


class PausingAnswer(str):
    """The last answer of a conversation: after it SAM waits for a wake phrase again."""

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class WakeEvent:
    """A wake phrase was heard. Carries no audio and no other words."""

    phrase_id: str
    detected_at: float
    model: str


@runtime_checkable
class WakeDetector(SpeechModel, Protocol):
    def process(self, pcm: bytes) -> str | None:
        """Feed 16 kHz mono 16-bit audio; return a phrase id when one is heard."""
        ...

    def reset(self) -> None:
        """Forget all audio heard so far."""
        ...


@runtime_checkable
class TextToSpeech(SpeechModel, Protocol):
    def synthesize(self, text: str, *, pace: float = 1.0) -> Iterator[AudioClip]:
        """Yield audio piece by piece, so playback can start early and stop quickly.

        `pace` multiplies the speed from the settings.
        """
        ...
