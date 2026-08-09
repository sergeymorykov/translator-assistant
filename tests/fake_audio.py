"""A fake audio backend, so the audio layer can be tested without hardware."""

from __future__ import annotations

import math
import struct
import threading
import time
from types import TracebackType

from audio.backend import AudioBackendError
from core.models.audio import AudioDeviceInfo, AudioFrame, SampleFormat
from core.models.enums import AudioDeviceRole

RATE = 16000


def make_device(role: AudioDeviceRole, name: str = "fake") -> AudioDeviceInfo:
    """A device description for one role."""
    return AudioDeviceInfo(
        device_id=f"{role.value}:{name}",
        name=f"{name} ({role.value})",
        role=role,
        max_channels=2,
        default_sample_rate=RATE,
    )


def silence(frames: int, *, sample_rate: int = RATE) -> AudioFrame:
    """A silent mono block."""
    return AudioFrame(
        samples=b"\x00\x00" * frames,
        sample_rate=sample_rate,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )


def tone(frames: int, *, amplitude: int = 12000, sample_rate: int = RATE) -> AudioFrame:
    """A loud mono block that any detector should call speech."""
    step = 2 * math.pi * 220.0 / sample_rate
    payload = struct.pack(
        f"<{frames}h", *(int(amplitude * math.sin(step * i)) for i in range(frames))
    )
    return AudioFrame(
        samples=payload,
        sample_rate=sample_rate,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )


_SILENCE_PACE_S = 0.02
"""How fast the endless tail of silence is handed out.

A real device paces its reads; without that the capture thread spins as fast as
the processor allows and floods the bus, so nothing waiting on the bus to go
quiet can ever finish. Only the tail is paced - the scripted blocks still come
back at once, so tests that only care about those keep their speed.
"""


class FakeCaptureStream:
    """Hands out a scripted sequence of blocks, then silence forever."""

    def __init__(self, blocks: list[AudioFrame]) -> None:
        self._blocks = list(blocks)
        self._index = 0
        self.closed = False
        self.exhausted = threading.Event()

    def read(self, frames: int) -> AudioFrame:
        """Return the next scripted block."""
        if self.closed:
            raise AudioBackendError("stream is closed")
        if self._index < len(self._blocks):
            block = self._blocks[self._index]
            self._index += 1
            if self._index == len(self._blocks):
                self.exhausted.set()
            return block
        self.exhausted.set()
        time.sleep(_SILENCE_PACE_S)
        return silence(frames)

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> FakeCaptureStream:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class FakePlaybackStream:
    """Records what was played instead of making a sound."""

    def __init__(self) -> None:
        self.written: list[AudioFrame] = []
        self.closed = False
        self.received = threading.Event()

    def write(self, frame: AudioFrame) -> None:
        if self.closed:
            raise AudioBackendError("stream is closed")
        self.written.append(frame)
        self.received.set()

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> FakePlaybackStream:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class FakeAudioBackend:
    """An audio system with predictable devices and no sound."""

    def __init__(
        self,
        *,
        devices: tuple[AudioDeviceInfo, ...] | None = None,
        capture_blocks: list[AudioFrame] | None = None,
        fail_enumeration: bool = False,
        fail_capture: bool = False,
        fail_playback: bool = False,
    ) -> None:
        self._devices = devices if devices is not None else _default_devices()
        self._capture_blocks = capture_blocks or []
        self._fail_enumeration = fail_enumeration
        self._fail_capture = fail_capture
        self._fail_playback = fail_playback
        self.captures: list[FakeCaptureStream] = []
        self.players: list[FakePlaybackStream] = []

    def devices(self) -> tuple[AudioDeviceInfo, ...]:
        if self._fail_enumeration:
            raise AudioBackendError("no audio system")
        return self._devices

    def open_capture(
        self,
        device: AudioDeviceInfo,
        *,
        sample_rate: int = RATE,
        channels: int = 1,
        block_frames: int = 512,
    ) -> FakeCaptureStream:
        if self._fail_capture:
            raise AudioBackendError(f"cannot open {device.name}")
        if device.role is AudioDeviceRole.MONITOR_OUTPUT:
            raise AudioBackendError("cannot capture from an output device")
        stream = FakeCaptureStream(self._capture_blocks)
        self.captures.append(stream)
        return stream

    def open_playback(
        self,
        device: AudioDeviceInfo,
        *,
        sample_rate: int = RATE,
        channels: int = 1,
        block_frames: int = 512,
    ) -> FakePlaybackStream:
        if self._fail_playback:
            raise AudioBackendError(f"cannot open {device.name}")
        if device.role is not AudioDeviceRole.MONITOR_OUTPUT:
            raise AudioBackendError("the prompter may only play into the monitor output")
        stream = FakePlaybackStream()
        self.players.append(stream)
        return stream


def _default_devices() -> tuple[AudioDeviceInfo, ...]:
    return tuple(make_device(role) for role in AudioDeviceRole)
