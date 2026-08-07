"""AudioFrame arithmetic for both sample formats."""

from __future__ import annotations

import pytest

from core.models.audio import AudioFrame, SampleFormat


def frame(
    samples: bytes, *, channels: int = 1, fmt: SampleFormat = SampleFormat.INT16
) -> AudioFrame:
    """Build a frame with a fixed sample rate."""
    return AudioFrame(
        samples=samples,
        sample_rate=16000,
        channels=channels,
        sample_format=fmt,
        timestamp=0.0,
    )


def test_int16_mono_frame_count() -> None:
    assert frame(b"\x00\x00" * 1600).frame_count == 1600


def test_int16_mono_duration() -> None:
    assert frame(b"\x00\x00" * 1600).duration_ms == pytest.approx(100.0)


def test_int16_stereo_counts_per_channel() -> None:
    stereo = frame(b"\x00\x00\x00\x00" * 1600, channels=2)
    assert stereo.frame_count == 1600
    assert stereo.duration_ms == pytest.approx(100.0)


def test_float32_mono() -> None:
    mono = frame(b"\x00" * 4 * 800, fmt=SampleFormat.FLOAT32)
    assert mono.frame_count == 800
    assert mono.duration_ms == pytest.approx(50.0)


def test_float32_stereo() -> None:
    stereo = frame(b"\x00" * 8 * 800, channels=2, fmt=SampleFormat.FLOAT32)
    assert stereo.frame_count == 800
    assert stereo.duration_ms == pytest.approx(50.0)


def test_empty_frame() -> None:
    empty = frame(b"")
    assert empty.is_empty
    assert empty.frame_count == 0
    assert empty.duration_ms == 0.0


def test_truncated_buffer_is_rejected() -> None:
    """A buffer that is not a whole number of frames is a bug, not audio."""
    with pytest.raises(ValueError, match="whole number of frames"):
        frame(b"\x00\x00\x00", channels=2)


def test_invalid_sample_rate() -> None:
    with pytest.raises(ValueError, match="sample_rate"):
        AudioFrame(
            samples=b"",
            sample_rate=0,
            channels=1,
            sample_format=SampleFormat.INT16,
            timestamp=0.0,
        )


def test_invalid_channel_count() -> None:
    with pytest.raises(ValueError, match="channels"):
        AudioFrame(
            samples=b"",
            sample_rate=16000,
            channels=0,
            sample_format=SampleFormat.INT16,
            timestamp=0.0,
        )


def test_sample_widths() -> None:
    assert SampleFormat.INT16.bytes_per_sample == 2
    assert SampleFormat.FLOAT32.bytes_per_sample == 4
