"""Audio backend built on the ``soundcard`` library.

Chosen because it is the one that offers WASAPI loopback on Windows, which is
how the meeting audio is captured. Its API is blocking, so every stream is
driven from its own thread.
"""

from __future__ import annotations

import logging
from types import TracebackType
from typing import Any

import numpy as np
import soundcard

from audio.backend import AudioBackendError
from audio.conversion import from_numpy, to_numpy
from config import settings
from core.models.audio import AudioDeviceInfo, AudioFrame
from core.models.enums import AudioDeviceRole

logger = logging.getLogger(__name__)

_MAX_OUTPUT_CHANNELS = 2
"""Headphones are two ears. Surround devices get the same signal in front."""


class SoundcardCaptureStream:
    """A microphone or loopback stream."""

    def __init__(self, recorder: Any, *, sample_rate: int) -> None:
        self._recorder = recorder
        self._sample_rate = sample_rate
        self._position = 0.0

    def read(self, frames: int) -> AudioFrame:
        """Block until ``frames`` samples per channel are available."""
        try:
            block = self._recorder.record(numframes=frames)
        except Exception as error:
            raise AudioBackendError(f"capture failed: {error}") from error
        frame = from_numpy(block, sample_rate=self._sample_rate, timestamp=self._position)
        self._position += frame.duration_ms / 1000.0
        return frame

    def close(self) -> None:
        """Release the device."""
        _exit_quietly(self._recorder)

    def __enter__(self) -> SoundcardCaptureStream:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class SoundcardPlaybackStream:
    """A stream towards the user's headphones."""

    def __init__(self, player: Any, *, channels: int) -> None:
        self._player = player
        self._channels = channels

    def write(self, frame: AudioFrame) -> None:
        """Block until the device has accepted the block.

        Synthesis is mono and headphones are not. A mono block handed to a
        stereo device fills the first channel and leaves the other silent, so
        the prompter was heard in one ear; the same samples go to both.
        """
        block = to_numpy(frame)
        if block.shape[1] < self._channels:
            block = np.repeat(block[:, :1], self._channels, axis=1)
        try:
            self._player.play(block)
        except Exception as error:
            raise AudioBackendError(f"playback failed: {error}") from error

    def close(self) -> None:
        """Release the device."""
        _exit_quietly(self._player)

    def __enter__(self) -> SoundcardPlaybackStream:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class SoundcardBackend:
    """Enumerates devices and opens streams through ``soundcard``."""

    def devices(self) -> tuple[AudioDeviceInfo, ...]:
        """Every device, tagged with the role it can serve."""
        try:
            microphones = soundcard.all_microphones(include_loopback=True)
            speakers = soundcard.all_speakers()
        except Exception as error:
            raise AudioBackendError(f"device enumeration failed: {error}") from error
        found = [_describe_input(device) for device in microphones]
        found.extend(_describe_output(device) for device in speakers)
        return tuple(found)

    def open_capture(
        self,
        device: AudioDeviceInfo,
        *,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        channels: int = settings.AUDIO_CHANNELS,
        block_frames: int = 0,
    ) -> SoundcardCaptureStream:
        """Open a microphone or loopback stream."""
        if device.role is AudioDeviceRole.MONITOR_OUTPUT:
            raise AudioBackendError("cannot capture from an output device")
        microphone = _find_microphone(device)
        recorder = microphone.recorder(
            samplerate=sample_rate, channels=channels, blocksize=block_frames or None
        )
        return SoundcardCaptureStream(_enter(recorder, device), sample_rate=sample_rate)

    def open_playback(
        self,
        device: AudioDeviceInfo,
        *,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        channels: int = settings.AUDIO_CHANNELS,
        block_frames: int = 0,
    ) -> SoundcardPlaybackStream:
        """Open a stream to the headphones.

        Only ``MONITOR_OUTPUT`` is accepted: the prompter is never routed
        anywhere the other participant could hear it.
        """
        if device.role is not AudioDeviceRole.MONITOR_OUTPUT:
            raise AudioBackendError("the prompter may only play into the monitor output")
        speaker = _find_speaker(device)
        # Opened with the device's own channels rather than the one synthesis
        # produces, so that headphones are driven in both ears.
        playing = max(channels, min(device.max_channels, _MAX_OUTPUT_CHANNELS))
        player = speaker.player(
            samplerate=sample_rate, channels=playing, blocksize=block_frames or None
        )
        return SoundcardPlaybackStream(_enter(player, device), channels=playing)


def _describe_input(device: Any) -> AudioDeviceInfo:
    role = (
        AudioDeviceRole.SYSTEM_LOOPBACK
        if getattr(device, "isloopback", False)
        else AudioDeviceRole.MICROPHONE
    )
    return AudioDeviceInfo(
        device_id=str(device.id),
        name=str(device.name),
        role=role,
        max_channels=int(device.channels) if isinstance(device.channels, int) else 2,
        default_sample_rate=settings.AUDIO_SAMPLE_RATE,
    )


def _describe_output(device: Any) -> AudioDeviceInfo:
    return AudioDeviceInfo(
        device_id=str(device.id),
        name=str(device.name),
        role=AudioDeviceRole.MONITOR_OUTPUT,
        max_channels=int(device.channels) if isinstance(device.channels, int) else 2,
        default_sample_rate=settings.AUDIO_SAMPLE_RATE,
    )


def _find_microphone(device: AudioDeviceInfo) -> Any:
    try:
        return soundcard.get_microphone(
            device.device_id,
            include_loopback=device.role is AudioDeviceRole.SYSTEM_LOOPBACK,
        )
    except Exception as error:
        raise AudioBackendError(f"input device {device.name!r} is unavailable: {error}") from error


def _find_speaker(device: AudioDeviceInfo) -> Any:
    try:
        return soundcard.get_speaker(device.device_id)
    except Exception as error:
        raise AudioBackendError(f"output device {device.name!r} is unavailable: {error}") from error


def _enter(stream: Any, device: AudioDeviceInfo) -> Any:
    """Open the blocking context manager the library hands out."""
    try:
        return stream.__enter__()
    except Exception as error:
        raise AudioBackendError(f"could not open {device.name!r}: {error}") from error


def _exit_quietly(stream: Any) -> None:
    """Closing a device must never raise on the way out."""
    try:
        stream.__exit__(None, None, None)
    except Exception:
        logger.debug("Ignoring error while closing an audio stream", exc_info=True)
