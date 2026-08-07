"""Audio data models.

Audio is passed around as :class:`AudioFrame` rather than raw ``bytes`` so that
switching between sample formats never changes an event or a protocol.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum, unique

from core.models.enums import AudioDeviceRole


@unique
class SampleFormat(StrEnum):
    """Binary layout of the samples inside an :class:`AudioFrame`."""

    INT16 = "int16"
    FLOAT32 = "float32"

    @property
    def bytes_per_sample(self) -> int:
        """Size of a single sample of one channel."""
        return 2 if self is SampleFormat.INT16 else 4


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioFrame:
    """An immutable block of PCM audio.

    ``samples`` holds the raw interleaved buffer; its interpretation is given by
    ``sample_format``. Keeping the buffer as ``bytes`` lets the core layer stay
    free of numpy, which only the audio layer needs.
    """

    samples: bytes
    sample_rate: int
    channels: int
    sample_format: SampleFormat
    timestamp: float

    def __post_init__(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if self.channels <= 0:
            raise ValueError("channels must be positive")
        if len(self.samples) % self._bytes_per_frame:
            raise ValueError("samples length is not a whole number of frames")

    @property
    def _bytes_per_frame(self) -> int:
        return self.sample_format.bytes_per_sample * self.channels

    @property
    def frame_count(self) -> int:
        """Number of samples per channel."""
        return len(self.samples) // self._bytes_per_frame

    @property
    def duration_ms(self) -> float:
        """Duration of the frame in milliseconds."""
        return self.frame_count * 1000.0 / self.sample_rate

    @property
    def is_empty(self) -> bool:
        """True when the frame carries no audio."""
        return not self.samples


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioDeviceInfo:
    """A device offered to the user for one of the three roles."""

    device_id: str
    name: str
    role: AudioDeviceRole
    max_channels: int
    default_sample_rate: int
