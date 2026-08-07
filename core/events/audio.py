"""Audio capture and voice activity events."""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import AudioDeviceRole, Event
from core.models.audio import AudioDeviceInfo, AudioFrame


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioDevicesEnumerated(Event):
    """Devices available for selection, published for the UI."""

    devices: tuple[AudioDeviceInfo, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioDeviceSelected(Event):
    """The user bound a device to one of the three roles."""

    role: AudioDeviceRole
    device: AudioDeviceInfo


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioCaptureStarted(Event):
    """Capture from a device began."""

    role: AudioDeviceRole


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioCaptureStopped(Event):
    """Capture from a device ended."""

    role: AudioDeviceRole


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioChunkCaptured(Event):
    """A raw block of audio straight from a capture device."""

    frame: AudioFrame


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeechStarted(Event):
    """Voice activity detected.

    On the inbound pipeline this event triggers barge-in.
    """


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeechEnded(Event):
    """Voice activity ended."""

    duration_ms: float


@dataclass(frozen=True, slots=True, kw_only=True)
class UtteranceCaptured(Event):
    """A complete utterance ready for speech recognition."""

    frame: AudioFrame
