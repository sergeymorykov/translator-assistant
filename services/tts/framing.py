"""Turning what a voice engine produces into what playback consumes.

An engine speaks at its own sample rate and in blocks of its own choosing: Piper
hands over a whole sentence at 22.05 kHz. Playback needs the project rate and
small blocks, because the first block is what starts the sound and a barge-in
must fall silent within one block.

Resampling keeps its position between calls, so feeding a phrase in pieces gives
exactly the signal that resampling it in one go would - the alternative is a
discontinuity, and therefore a click, at every block boundary.
"""

from __future__ import annotations

import math
from collections.abc import Iterator

import numpy as np
from numpy.typing import NDArray

from config import settings
from core.models.audio import AudioFrame, SampleFormat

_EMPTY = np.zeros(0, dtype=np.int16)


class PcmStream:
    """Accumulates engine PCM and hands out fixed size playback frames."""

    def __init__(
        self,
        *,
        source_rate: int,
        target_rate: int = settings.AUDIO_SAMPLE_RATE,
        chunk_ms: float = settings.TTS_CHUNK_MS,
    ) -> None:
        if source_rate <= 0 or target_rate <= 0:
            raise ValueError("sample rates must be positive")
        if chunk_ms <= 0:
            raise ValueError("chunk_ms must be positive")
        self._target_rate = target_rate
        self._ratio = source_rate / target_rate
        self._chunk_frames = max(1, int(target_rate * chunk_ms / 1000))
        self._pending = _EMPTY
        """Source samples that are still needed for interpolation."""
        self._base = 0
        """Absolute index of ``_pending[0]`` in the source signal."""
        self._produced = 0
        """Output samples resampled so far."""
        self._ready = _EMPTY
        """Output samples not yet handed out as a whole frame."""
        self._emitted = 0
        """Output samples already handed out, which is also the timestamp."""

    @property
    def chunk_frames(self) -> int:
        """How many samples one playback frame carries."""
        return self._chunk_frames

    def feed(self, pcm: bytes) -> Iterator[AudioFrame]:
        """Take raw int16 mono PCM and yield every complete frame it allows."""
        self._pending = np.concatenate((self._pending, np.frombuffer(pcm, dtype=np.int16)))
        self._append(self._resample(complete=False))
        yield from self._drain(final=False)

    def flush(self) -> Iterator[AudioFrame]:
        """Yield the tail, including a last frame shorter than the others."""
        self._append(self._resample(complete=True))
        self._pending = _EMPTY
        yield from self._drain(final=True)

    # -- internals ---------------------------------------------------------

    def _resample(self, *, complete: bool) -> NDArray[np.int16]:
        """Convert as many source samples as are safely interpolatable.

        Until the phrase is over the last source sample is held back: its
        right-hand neighbour has not arrived yet, and interpolating without it
        would clamp the curve and then correct itself on the next call.
        """
        available = self._base + self._pending.size - (0 if complete else 1)
        wanted = max(0, math.ceil(available / self._ratio) - self._produced)
        if wanted == 0 or self._pending.size == 0:
            return _EMPTY
        positions = (self._produced + np.arange(wanted)) * self._ratio - self._base
        values = np.asarray(
            np.interp(positions, np.arange(self._pending.size), self._pending)
        )
        self._produced += wanted
        self._discard(math.floor(self._produced * self._ratio))
        return values.round().astype(np.int16)

    def _discard(self, first_needed: int) -> None:
        """Drop source samples no future output position can reach back to."""
        dropped = min(max(first_needed - self._base, 0), self._pending.size)
        self._pending = self._pending[dropped:]
        self._base += dropped

    def _append(self, samples: NDArray[np.int16]) -> None:
        if samples.size:
            self._ready = np.concatenate((self._ready, samples))

    def _drain(self, *, final: bool) -> Iterator[AudioFrame]:
        """Cut the buffered output into frames of the agreed size."""
        while self._ready.size >= self._chunk_frames:
            yield self._frame(self._ready[: self._chunk_frames])
            self._ready = self._ready[self._chunk_frames :]
        if final and self._ready.size:
            yield self._frame(self._ready)
            self._ready = _EMPTY

    def _frame(self, samples: NDArray[np.int16]) -> AudioFrame:
        frame = AudioFrame(
            samples=samples.tobytes(),
            sample_rate=self._target_rate,
            channels=1,
            sample_format=SampleFormat.INT16,
            timestamp=self._emitted / self._target_rate,
        )
        self._emitted += samples.size
        return frame


def to_mono_pcm(pcm: bytes, channels: int) -> bytes:
    """Average interleaved int16 channels down to one.

    Voices are mono, but the protocol cannot promise it, and the monitor output
    is opened with a fixed channel count.
    """
    if channels <= 1:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16).reshape(-1, channels)
    mono: NDArray[np.int16] = samples.mean(axis=1).astype(np.int16)
    return mono.tobytes()
