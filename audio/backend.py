"""Audio backend protocol.

The rest of the application talks to audio through these types only, so the
concrete library stays replaceable and the tests need no sound hardware.
"""

from __future__ import annotations

from types import TracebackType
from typing import Protocol, runtime_checkable

from core.models.audio import AudioDeviceInfo, AudioFrame


@runtime_checkable
class CaptureStream(Protocol):
    """An open capture stream. Blocking, so it is driven from its own thread."""

    def read(self, frames: int) -> AudioFrame:
        """Return the next block, waiting for it if necessary."""
        ...

    def close(self) -> None:
        """Release the device."""
        ...

    def __enter__(self) -> CaptureStream: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


@runtime_checkable
class PlaybackStream(Protocol):
    """An open playback stream towards the user's headphones."""

    def write(self, frame: AudioFrame) -> None:
        """Play one block, waiting until the device has room for it."""
        ...

    def close(self) -> None:
        """Release the device."""
        ...

    def __enter__(self) -> PlaybackStream: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


@runtime_checkable
class AudioBackend(Protocol):
    """Enumerates devices and opens streams.

    ``SYSTEM_LOOPBACK`` devices capture what the meeting is playing; there is no
    way to open a stream towards the meeting, by design.
    """

    def devices(self) -> tuple[AudioDeviceInfo, ...]:
        """Every device, already tagged with the role it can serve."""
        ...

    def open_capture(
        self, device: AudioDeviceInfo, *, sample_rate: int, channels: int, block_frames: int
    ) -> CaptureStream:
        """Open a microphone or loopback stream."""
        ...

    def open_playback(
        self, device: AudioDeviceInfo, *, sample_rate: int, channels: int, block_frames: int
    ) -> PlaybackStream:
        """Open a stream to the headphones."""
        ...


class AudioBackendError(RuntimeError):
    """The audio system refused a request.

    Raised instead of library specific exceptions so the pipeline can degrade
    without knowing which backend is in use.
    """
