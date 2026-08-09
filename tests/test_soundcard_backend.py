"""The soundcard backend: what it does to a block before the device sees it."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from audio.soundcard_backend import SoundcardPlaybackStream
from core.models.audio import AudioFrame, SampleFormat


class FakePlayer:
    """Records the array handed to the device."""

    def __init__(self) -> None:
        self.played: list[np.ndarray] = []

    def play(self, block: Any) -> None:
        self.played.append(np.asarray(block))


def mono(samples: int = 4, amplitude: int = 8000) -> AudioFrame:
    """What synthesis produces: one channel."""
    payload = np.full(samples, amplitude, dtype=np.int16)
    return AudioFrame(
        samples=payload.tobytes(),
        sample_rate=16000,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )


def test_a_mono_phrase_reaches_both_ears() -> None:
    """Handed to a stereo device as one channel it was heard in one ear only."""
    player = FakePlayer()
    stream = SoundcardPlaybackStream(player, channels=2)

    stream.write(mono())

    block = player.played[0]
    assert block.shape[1] == 2
    assert np.array_equal(block[:, 0], block[:, 1]), "both ears get the same sound"


def test_a_mono_device_is_left_alone() -> None:
    player = FakePlayer()
    stream = SoundcardPlaybackStream(player, channels=1)

    stream.write(mono())

    assert player.played[0].shape[1] == 1


def test_a_failing_device_is_reported_as_a_backend_error() -> None:
    """Vendor exceptions must not reach the pipeline unchanged."""
    from audio.backend import AudioBackendError

    class Broken(FakePlayer):
        def play(self, block: Any) -> None:
            raise RuntimeError("device gone")

    stream = SoundcardPlaybackStream(Broken(), channels=2)

    with pytest.raises(AudioBackendError):
        stream.write(mono())
