"""Decoding the MP3 an online voice returns into playback blocks.

The online voice offers MP3 and nothing else, while playback needs PCM at the
project rate. Decoding therefore happens as the bytes arrive, packet by packet:
waiting for the whole file would turn a streaming provider into the kind that
:mod:`services.tts.tts_provider` exists to forbid.

Decoding one packet is a few hundred microseconds of C, so it stays on the event
loop instead of paying for a thread hop per block.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import numpy as np

from config import settings
from core.models.audio import AudioFrame
from core.models.health import ServiceKind
from services.errors import ProviderError, ProviderUnavailableError
from services.tts.framing import PcmStream

logger = logging.getLogger(__name__)


class Mp3Stream:
    """Turns a stream of MP3 bytes into frames the monitor output accepts."""

    def __init__(
        self,
        *,
        target_rate: int = settings.AUDIO_SAMPLE_RATE,
        chunk_ms: float = settings.TTS_CHUNK_MS,
    ) -> None:
        self._codec, self._resampler = _open_decoder(target_rate)
        # The resampler already delivers the project rate, so this only cuts the
        # decoded audio into blocks of the agreed size.
        self._pcm = PcmStream(
            source_rate=target_rate, target_rate=target_rate, chunk_ms=chunk_ms
        )
        self._decoded = 0

    @property
    def is_silent(self) -> bool:
        """Whether nothing at all could be decoded so far."""
        return self._decoded == 0

    def feed(self, data: bytes) -> Iterator[AudioFrame]:
        """Take the next piece of the MP3 and yield every frame it completes."""
        try:
            packets = self._codec.parse(data)
        except Exception as error:
            raise ProviderError(ServiceKind.TTS, f"could not parse the audio: {error}") from error
        for packet in packets:
            yield from self._decode(packet)

    def flush(self) -> Iterator[AudioFrame]:
        """Yield the tail once the voice has stopped sending."""
        yield from self._decode(None)
        yield from self._pcm.flush()

    # -- internals ---------------------------------------------------------

    def _decode(self, packet: Any) -> Iterator[AudioFrame]:
        """Decode one packet, or skip it.

        A single unreadable packet costs a few tens of milliseconds of speech,
        which is not worth losing the phrase over; a stream that yields nothing
        at all is caught by :attr:`is_silent` instead.
        """
        try:
            decoded = self._codec.decode(packet)
        except Exception as error:
            logger.warning("Skipping an unreadable block of the voice stream: %s", error)
            return
        for block in decoded:
            self._decoded += 1
            for resampled in self._resampler.resample(block):
                yield from self._pcm.feed(_int16_bytes(resampled))


def _open_decoder(target_rate: int) -> tuple[Any, Any]:
    """The MP3 decoder and the resampler down to the project rate."""
    try:
        import av
    except ImportError as error:
        raise ProviderUnavailableError(
            ServiceKind.TTS,
            "decoding the online voice needs PyAV; install it with "
            'pip install -e ".[edge]"',
        ) from error
    return (
        av.CodecContext.create("mp3", "r"),
        av.AudioResampler(format="s16", layout="mono", rate=target_rate),
    )


def _int16_bytes(block: Any) -> bytes:
    """The decoded block as a flat int16 buffer."""
    return np.ascontiguousarray(block.to_ndarray().reshape(-1), dtype=np.int16).tobytes()
