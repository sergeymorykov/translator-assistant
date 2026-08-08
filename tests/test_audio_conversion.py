"""Conversion between AudioFrame and numpy."""

from __future__ import annotations

import numpy as np
import pytest

from audio.conversion import concat, from_numpy, rms, to_mono, to_numpy
from core.models.audio import AudioFrame, SampleFormat
from tests.fake_audio import RATE, silence, tone


def test_int16_round_trip_preserves_the_signal() -> None:
    original = tone(160)
    samples = to_numpy(original)
    restored = from_numpy(samples, sample_rate=RATE, timestamp=0.0)
    assert restored.samples == original.samples


def test_int16_is_scaled_into_minus_one_to_one() -> None:
    samples = to_numpy(tone(160, amplitude=32767))
    assert samples.max() <= 1.0
    assert samples.min() >= -1.0
    assert samples.max() > 0.9


def test_shape_is_frames_by_channels() -> None:
    stereo = AudioFrame(
        samples=b"\x00\x00\x00\x00" * 100,
        sample_rate=RATE,
        channels=2,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )
    assert to_numpy(stereo).shape == (100, 2)


def test_float32_round_trip() -> None:
    block = np.linspace(-0.5, 0.5, 128, dtype=np.float32).reshape(-1, 1)
    frame = from_numpy(block, sample_rate=RATE, timestamp=0.0, sample_format=SampleFormat.FLOAT32)
    assert frame.sample_format is SampleFormat.FLOAT32
    assert np.allclose(to_numpy(frame), block)


def test_values_outside_the_range_are_clipped() -> None:
    block = np.array([[2.0], [-2.0]], dtype=np.float32)
    frame = from_numpy(block, sample_rate=RATE, timestamp=0.0)
    restored = to_numpy(frame)
    assert restored.max() <= 1.0
    assert restored.min() >= -1.0


def test_to_mono_averages_the_channels() -> None:
    """Loopback capture is stereo; recognition needs mono."""
    block = np.array([[1.0, -1.0], [0.5, 0.5]], dtype=np.float32)
    stereo = from_numpy(block, sample_rate=RATE, timestamp=0.0)
    mono = to_mono(stereo)
    assert mono.channels == 1
    assert np.allclose(to_numpy(mono).ravel(), [0.0, 0.5], atol=1e-4)


def test_to_mono_leaves_mono_untouched() -> None:
    frame = tone(80)
    assert to_mono(frame) is frame


def test_concat_joins_frames_in_order() -> None:
    joined = concat([tone(80), silence(80)])
    assert joined.frame_count == 160
    assert joined.duration_ms == pytest.approx(10.0)


def test_concat_rejects_mismatched_frames() -> None:
    other = AudioFrame(
        samples=b"\x00\x00" * 80,
        sample_rate=8000,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )
    with pytest.raises(ValueError, match="sample rate"):
        concat([tone(80), other])


def test_concat_rejects_an_empty_list() -> None:
    with pytest.raises(ValueError, match="empty"):
        concat([])


def test_rms_separates_speech_from_silence() -> None:
    assert rms(silence(160)) == 0.0
    assert rms(tone(160)) > 0.1


def test_rms_of_an_empty_frame_is_zero() -> None:
    assert rms(silence(0)) == 0.0
