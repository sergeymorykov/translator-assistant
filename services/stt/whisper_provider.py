"""Speech recognition with faster-whisper.

Transcription is blocking and CPU or GPU bound, so it runs in a worker thread
and reaches the loop through a queue; the event loop keeps serving the interface
while a phrase is being recognized.

The provider streams: each Whisper segment is published as it appears, and the
joined text becomes the final transcript.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from audio.conversion import to_mono_samples
from config import settings
from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderError, ProviderUnavailableError
from services.stt.model_pool import WhisperModelPool
from services.stt.stt_provider import TranscriptChunk

logger = logging.getLogger(__name__)

_BEAM_SIZE = 1
"""Greedy decoding: beam search costs more time than the accuracy is worth here."""

_END = object()
"""Sentinel marking the end of the segment stream."""


class WhisperSpeechToTextProvider:
    """Recognizes one language using the shared Whisper model."""

    def __init__(
        self,
        language: Language,
        pool: WhisperModelPool,
        *,
        beam_size: int = _BEAM_SIZE,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
    ) -> None:
        self._language = language
        self._pool = pool
        self._beam_size = beam_size
        self._sample_rate = sample_rate
        self._closed = False

    @property
    def language(self) -> Language:
        """Language this instance recognizes."""
        return self._language

    async def preload(self) -> bool:
        """Load and warm up the model. Returns False when it is unavailable."""
        try:
            await asyncio.to_thread(self._pool.acquire)
        except ProviderError as error:
            logger.warning("Speech recognition unavailable: %s", error.message)
            return False
        return True

    async def transcribe(self, frame: AudioFrame) -> AsyncIterator[TranscriptChunk]:
        """Stream partial transcripts, ending with the complete one."""
        self._guard()
        samples = to_mono_samples(frame, sample_rate=self._sample_rate)
        if samples.size == 0:
            yield TranscriptChunk(text="", confidence=0.0, is_final=True)
            return

        queue: asyncio.Queue[Any] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        worker = asyncio.create_task(
            asyncio.to_thread(self._produce, samples, queue, loop),
            name=f"whisper:{self._language.value}",
        )
        # Not awaited in a finally block: a consumer may stop early - barge-in
        # does exactly that - and awaiting while the generator is being closed
        # raises "async generator ignored GeneratorExit". The thread finishes on
        # its own; this only makes sure its failure is not swallowed.
        worker.add_done_callback(_report_worker_failure)
        async for chunk in self._consume(queue):
            yield chunk

    async def aclose(self) -> None:
        """Stop accepting work. The model itself belongs to the pool."""
        self._closed = True

    # -- internals ---------------------------------------------------------

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.STT, "provider is closed")

    def _produce(
        self, samples: Any, queue: asyncio.Queue[Any], loop: asyncio.AbstractEventLoop
    ) -> None:
        """Run Whisper and hand each segment to the loop. Runs in a thread."""

        def emit(item: Any) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, item)

        try:
            model = self._pool.acquire()
            segments, _info = model.transcribe(
                samples,
                language=self._language.value,
                beam_size=self._beam_size,
            )
            for segment in segments:
                emit(segment)
        except ProviderError as error:
            emit(error)
        except Exception as error:
            emit(ProviderError(ServiceKind.STT, f"transcription failed: {error}"))
        finally:
            emit(_END)

    async def _consume(self, queue: asyncio.Queue[Any]) -> AsyncIterator[TranscriptChunk]:
        """Turn Whisper segments into transcript chunks as they arrive."""
        parts: list[str] = []
        scores: list[float] = []
        while True:
            item = await queue.get()
            if item is _END:
                break
            if isinstance(item, ProviderError):
                raise item
            text = str(item.text).strip()
            if not text:
                continue
            parts.append(text)
            scores.append(_confidence_of(item))
            yield TranscriptChunk(
                text=" ".join(parts), confidence=min(scores), is_final=False
            )
        yield TranscriptChunk(
            text=" ".join(parts),
            confidence=min(scores) if scores else 0.0,
            is_final=True,
        )


def _report_worker_failure(task: asyncio.Task[None]) -> None:
    """Log a recognition thread that died, instead of losing the exception."""
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error("Recognition thread failed", exc_info=error)


def _confidence_of(segment: Any) -> float:
    """Turn Whisper's log probability into a 0..1 figure for the interface.

    ``avg_logprob`` is a log probability, so exponentiating it gives a usable
    scale; ``no_speech_prob`` then discounts segments Whisper suspects are not
    speech at all.
    """
    import math

    log_prob = float(getattr(segment, "avg_logprob", -1.0))
    no_speech = float(getattr(segment, "no_speech_prob", 0.0))
    confidence = math.exp(max(min(log_prob, 0.0), -10.0)) * (1.0 - no_speech)
    return max(0.0, min(1.0, confidence))
