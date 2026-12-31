"""Microphone and speaker access through `sounddevice` (PortAudio), imported only when used."""

from __future__ import annotations

import threading
import time
from types import ModuleType
from typing import Any

from sam.voice.errors import AudioDeviceError, VoiceBackendError, VoiceBusyError
from sam.voice.interfaces import BYTES_PER_SAMPLE, AudioClip, AudioDevice

# A working microphone delivers audio many times a second, even in silence.
STALL_TIMEOUT_S = 2.0
ROLLING_S = 2.0  # The most audio standby may ever hold.
_ROLLING_BLOCK_S = 0.1  # Wake up ten times a second, not a hundred.
INSTALL_HINT = "Start 'Install SAM.cmd' in SAM's folder and say yes to the voice packages."


def _sounddevice() -> ModuleType:
    try:
        import sounddevice
    except (ImportError, OSError) as exc:  # OSError: PortAudio library missing
        raise VoiceBackendError(f"Audio support is not installed. {INSTALL_HINT}") from exc
    return sounddevice


def _host_devices(sd: Any) -> list[tuple[int, dict[str, Any]]]:
    """Return devices of the default audio system only; Windows lists each one several times."""
    host = sd.query_hostapis(sd.default.hostapi if sd.default.hostapi >= 0 else 0)
    return [(i, sd.query_devices(i)) for i in host["devices"]]


def find_devices_again() -> None:
    """Start the sound library anew, so that it sees devices that were connected meanwhile.

    Only while nothing records or plays: it would lose the ground under its feet.
    """
    sd = _sounddevice()
    sd._terminate()
    sd._initialize()


def list_devices() -> list[AudioDevice]:
    """List microphones and speakers without opening any of them."""
    sd = _sounddevice()
    try:
        host = sd.query_hostapis(sd.default.hostapi if sd.default.hostapi >= 0 else 0)
        found = []
        for index, info in _host_devices(sd):
            for is_input, channels, default in (
                (True, "max_input_channels", "default_input_device"),
                (False, "max_output_channels", "default_output_device"),
            ):
                if info[channels] > 0:
                    found.append(AudioDevice(str(info["name"]), is_input, index == host[default]))
        return found
    except sd.PortAudioError as exc:
        raise AudioDeviceError("Windows did not return a list of audio devices.") from exc


def _find_device(sd: Any, name: str | None, *, is_input: bool) -> int | None:
    """Turn a configured device name (or part of one) into an index; None means default."""
    kind = "microphone" if is_input else "speaker"
    channels = "max_input_channels" if is_input else "max_output_channels"
    usable = [(i, d) for i, d in _host_devices(sd) if d[channels] > 0]
    if not usable:
        raise AudioDeviceError(f"No {kind} was found.")
    if name is None:
        return None
    for match in (
        lambda d: d["name"].lower() == name.lower(),
        lambda d: name.lower() in d["name"].lower(),
    ):
        hits = [i for i, d in usable if match(d)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise AudioDeviceError(f"More than one {kind} matches '{name}'; use the full name.")
    raise AudioDeviceError(f"The {kind} '{name}' was not found; see 'sam voice devices'.")


class Microphone:
    """Explicit push-to-record microphone. Audio stays in RAM and is capped in length."""

    def __init__(
        self, *, device: str | None = None, sample_rate: int = 16_000, max_seconds: float = 60.0
    ) -> None:
        self._device = device
        self._sample_rate = sample_rate
        self._max_bytes = int(max_seconds * sample_rate) * BYTES_PER_SAMPLE
        self._sample_rate_bytes = sample_rate * BYTES_PER_SAMPLE
        self._lock = threading.Lock()
        self._arrived = threading.Condition()
        self._rolling = False
        self._stream: Any = None
        self._buffer = bytearray()
        self._last_audio = 0.0

    @property
    def is_recording(self) -> bool:
        """True while the microphone is open."""
        return self._stream is not None

    @property
    def is_full(self) -> bool:
        """True once the maximum recording length is reached."""
        return len(self._buffer) >= self._max_bytes

    def _on_audio(self, indata: Any, _frames: int, _time: Any, _status: Any) -> None:
        with self._arrived:
            self._last_audio = time.monotonic()
            if self._rolling:
                self._buffer += bytes(indata)
                del self._buffer[: -int(ROLLING_S * self._sample_rate_bytes)]
                self._arrived.notify_all()
                return
            room = self._max_bytes - len(self._buffer)
            if room > 0:
                self._buffer += bytes(indata)[:room]

    def start(self, *, rolling: bool = False) -> None:
        sd = _sounddevice()
        with self._lock:
            if self._stream is not None:
                raise VoiceBusyError("The microphone is already recording.")
            self._buffer = bytearray()
            self._rolling = rolling
            stream = None
            try:
                stream = sd.RawInputStream(
                    blocksize=int(_ROLLING_BLOCK_S * self._sample_rate) if rolling else 0,
                    samplerate=self._sample_rate,
                    device=_find_device(sd, self._device, is_input=True),
                    channels=1,
                    dtype="int16",
                    callback=self._on_audio,
                )
                self._last_audio = time.monotonic()
                stream.start()
            except (sd.PortAudioError, ValueError) as exc:
                if stream is not None:
                    stream.close()
                raise AudioDeviceError(
                    "The microphone could not be opened. Check that it is connected, not in use, "
                    "and allowed in Windows Settings > Privacy & security > Microphone."
                ) from exc
            except BaseException:
                if stream is not None:
                    stream.close()
                raise
            self._stream = stream

    def read(self, timeout_s: float) -> bytes:
        with self._arrived:
            self._arrived.wait_for(lambda: self._buffer or self._stream is None, timeout_s)
            taken, self._buffer = bytes(self._buffer), bytearray()
            return taken

    def check(self) -> None:
        stream = self._stream
        if stream is None:
            return
        stalled = time.monotonic() - self._last_audio > STALL_TIMEOUT_S
        try:
            active = bool(stream.active)
        except _sounddevice().PortAudioError:  # The device is gone.
            active = False
        if stalled or not active:
            self.cancel()
            raise AudioDeviceError("The microphone stopped responding; the recording was dropped.")

    def _release(self) -> bytes:
        with self._lock:
            stream, self._stream = self._stream, None
            if stream is not None:
                try:
                    stream.abort(ignore_errors=True)
                finally:
                    stream.close(ignore_errors=True)
            with self._arrived:
                captured, self._buffer = bytes(self._buffer), bytearray()
                self._arrived.notify_all()
            return captured

    def stop(self) -> AudioClip:
        if self._stream is None:
            raise AudioDeviceError("The microphone is not recording.")
        return AudioClip(self._release(), self._sample_rate)

    def cancel(self) -> None:
        self._release()


def quieter(clip: AudioClip, volume: float) -> AudioClip:
    """The same sound at 0 to 100 percent of its volume."""
    if volume >= 1.0:
        return clip
    import numpy as np

    samples = np.frombuffer(clip.pcm, dtype="<i2") * max(0.0, volume)
    return AudioClip(samples.astype("<i2").tobytes(), clip.sample_rate)


class Speaker:
    """Plays one clip at a time and can be stopped at any moment."""

    def __init__(self, *, device: str | None = None, volume: float = 1.0) -> None:
        self._device = device
        self._volume = volume
        self._lock = threading.Lock()
        self._stream: Any = None

    @property
    def is_playing(self) -> bool:
        stream = self._stream
        if stream is None:
            return False
        try:
            return bool(stream.active)
        except _sounddevice().PortAudioError as exc:
            if self._stream is not stream:  # Stopped by another thread just now.
                return False
            raise AudioDeviceError("The speaker stopped responding.") from exc

    def play(self, clip: AudioClip) -> None:
        sd = _sounddevice()
        self.stop()
        clip = quieter(clip, self._volume)
        position = 0

        def on_audio(outdata: Any, _frames: int, _time: Any, _status: Any) -> None:
            nonlocal position
            size = len(outdata)
            chunk = clip.pcm[position : position + size]
            position += size
            outdata[: len(chunk)] = chunk
            if len(chunk) < size:
                outdata[len(chunk) :] = bytes(size - len(chunk))
                raise sd.CallbackStop

        with self._lock:
            stream = None
            try:
                stream = sd.RawOutputStream(
                    samplerate=clip.sample_rate,
                    device=_find_device(sd, self._device, is_input=False),
                    channels=1,
                    dtype="int16",
                    callback=on_audio,
                )
                stream.start()
            except (sd.PortAudioError, ValueError) as exc:
                if stream is not None:
                    stream.close()
                raise AudioDeviceError("The speaker could not be opened.") from exc
            except BaseException:
                if stream is not None:
                    stream.close()
                raise
            self._stream = stream

    def stop(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
            if stream is not None:
                try:
                    stream.abort(ignore_errors=True)
                finally:
                    stream.close(ignore_errors=True)
