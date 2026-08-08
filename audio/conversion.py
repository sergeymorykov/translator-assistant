"""Conversion between :class:`AudioFrame` and numpy buffers.

The core layer keeps audio as raw ``bytes`` so it never depends on numpy; the
audio layer is where numpy lives, so the conversion belongs here.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from core.models.audio import AudioFrame, SampleFormat

_DTYPES: dict[SampleFormat, type[np.generic]] = {
    SampleFormat.INT16: np.int16,
    SampleFormat.FLOAT32: np.float32,
}

_INT16_SCALE = 32767.0


def to_numpy(frame: AudioFrame) -> NDArray[np.float32]:
    """Interleaved samples as float32 in ``[-1, 1]``, shaped ``(frames, channels)``."""
    raw = np.frombuffer(frame.samples, dtype=_DTYPES[frame.sample_format])
    samples = raw.astype(np.float32)
    if frame.sample_format is SampleFormat.INT16:
        samples = samples / _INT16_SCALE
    return samples.reshape(-1, frame.channels)


def from_numpy(
    samples: NDArray[np.float32],
    *,
    sample_rate: int,
    timestamp: float,
    sample_format: SampleFormat = SampleFormat.INT16,
) -> AudioFrame:
    """Build a frame from a ``(frames, channels)`` float32 array."""
    block = np.atleast_2d(samples)
    channels = block.shape[1]
    if sample_format is SampleFormat.INT16:
        clipped = np.clip(block, -1.0, 1.0)
        payload = (clipped * _INT16_SCALE).astype(np.int16)
    else:
        payload = block.astype(np.float32)
    return AudioFrame(
        samples=payload.tobytes(),
        sample_rate=sample_rate,
        channels=channels,
        sample_format=sample_format,
        timestamp=timestamp,
    )


def to_mono(frame: AudioFrame) -> AudioFrame:
    """Average the channels down to one.

    Recognition works on mono, and loopback capture is usually stereo.
    """
    if frame.channels == 1:
        return frame
    mono = to_numpy(frame).mean(axis=1, keepdims=True)
    return from_numpy(
        mono,
        sample_rate=frame.sample_rate,
        timestamp=frame.timestamp,
        sample_format=frame.sample_format,
    )


def concat(frames: list[AudioFrame]) -> AudioFrame:
    """Join consecutive frames of one utterance into a single frame."""
    if not frames:
        raise ValueError("cannot concatenate an empty list of frames")
    first = frames[0]
    if any(f.sample_rate != first.sample_rate or f.channels != first.channels for f in frames):
        raise ValueError("frames must share sample rate and channel count")
    if any(f.sample_format is not first.sample_format for f in frames):
        raise ValueError("frames must share the sample format")
    return AudioFrame(
        samples=b"".join(frame.samples for frame in frames),
        sample_rate=first.sample_rate,
        channels=first.channels,
        sample_format=first.sample_format,
        timestamp=first.timestamp,
    )


def to_mono_samples(frame: AudioFrame, *, sample_rate: int) -> NDArray[np.float32]:
    """Flat mono float32 at the requested rate, the shape recognition expects."""
    mono = to_numpy(to_mono(frame)).ravel()
    if frame.sample_rate == sample_rate or mono.size == 0:
        return mono
    target = max(1, int(mono.size * sample_rate / frame.sample_rate))
    resampled = np.interp(
        np.linspace(0.0, mono.size, target, endpoint=False),
        np.arange(mono.size, dtype=np.float32),
        mono,
    )
    return resampled.astype(np.float32)


def rms(frame: AudioFrame) -> float:
    """Root mean square loudness in ``[0, 1]``; the basis of energy based VAD."""
    if frame.is_empty:
        return 0.0
    samples = to_numpy(frame)
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
