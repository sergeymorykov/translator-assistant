"""Real MP3 bytes for the online voice tests.

The online service only speaks MP3, so testing the provider against invented
bytes would test nothing. These are encoded with the same library that decodes
them, which is enough to exercise parsing, decoding, resampling and chunking.
"""

from __future__ import annotations

import math
import struct

import pytest

EDGE_RATE = 24000
"""What the online service actually sends."""


def mp3_tone(seconds: float = 1.0, *, rate: int = EDGE_RATE, hz: float = 220.0) -> bytes:
    """A sine wave as a bare MP3 frame stream, the way the service sends it.

    Deliberately not muxed into a file: the service streams naked MP3 frames,
    with no ID3 tag and no header written after the fact.
    """
    av = pytest.importorskip("av", reason="PyAV decodes the online voice")
    import numpy as np

    frames = int(rate * seconds)
    step = 2 * math.pi * hz / rate
    pcm = np.array(
        struct.unpack(f"<{frames}h", _tone_bytes(frames, step)), dtype=np.int16
    ).reshape(1, -1)

    encoder = av.CodecContext.create("mp3", "w")
    encoder.sample_rate = rate
    encoder.format = "s16p"
    encoder.layout = "mono"
    block = av.AudioFrame.from_ndarray(pcm, format="s16p", layout="mono")
    block.sample_rate = rate
    packets = [*encoder.encode(block), *encoder.encode(None)]
    return b"".join(bytes(packet) for packet in packets)


def _tone_bytes(frames: int, step: float) -> bytes:
    return struct.pack(f"<{frames}h", *(int(8000 * math.sin(step * i)) for i in range(frames)))


def split(data: bytes, pieces: int) -> list[bytes]:
    """Cut the MP3 the way a network stream would deliver it."""
    size = max(1, len(data) // pieces)
    return [data[i : i + size] for i in range(0, len(data), size)]
