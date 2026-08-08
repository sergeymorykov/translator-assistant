"""Speech synthesis with Piper.

Piper runs locally, which is why it is the default: the translation endpoint
already spends the whole latency budget, and a network voice on top of it would
put the prompter seconds behind the user.

Synthesis is blocking and CPU bound, so it runs in a worker thread and reaches
the loop through :func:`stream_from_thread`. Piper's own granularity is a
sentence; the audio is re-cut into small playback blocks on the way out, so the
first sound reaches the headphones without waiting for the phrase to finish.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from config import settings
from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderError, ProviderUnavailableError
from services.thread_stream import Emit, stream_from_thread
from services.tts.framing import PcmStream, to_mono_pcm
from services.tts.tts_provider import MarkSink
from services.tts.voice_pool import PiperVoicePool
from services.tts.word_marks import lay_out

logger = logging.getLogger(__name__)


class PiperTextToSpeechProvider:
    """Speaks the English prompt with a local Piper voice."""

    def __init__(
        self,
        pool: PiperVoicePool,
        *,
        language: Language = Language.EN,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        chunk_ms: float = settings.TTS_CHUNK_MS,
    ) -> None:
        self._pool = pool
        self._language = language
        self._sample_rate = sample_rate
        self._chunk_ms = chunk_ms
        self._closed = False

    @property
    def language(self) -> Language:
        """Language this instance speaks."""
        return self._language

    async def preload(self) -> bool:
        """Load and warm up the voice. False when it is unavailable."""
        try:
            await asyncio.to_thread(self._pool.acquire)
        except ProviderError as error:
            logger.warning("Speech synthesis unavailable: %s", error.message)
            return False
        return True

    async def synthesize(
        self, text: str, *, speed: float = 1.0, on_mark: MarkSink | None = None
    ) -> AsyncIterator[AudioFrame]:
        """Stream playback blocks while the voice is still generating."""
        self._guard()
        if speed <= 0:
            raise ValueError("speed must be positive")
        if not text.strip():
            return
        stream: PcmStream | None = None
        spoken_ms = 0.0
        chunks = stream_from_thread(
            lambda emit: self._produce(text, speed, emit), name="piper:synthesize"
        )
        async for chunk in chunks:
            if stream is None:
                stream = self._open(chunk)
            for frame in stream.feed(_pcm_of(chunk)):
                spoken_ms += frame.duration_ms
                yield frame
        if stream is not None:
            for frame in stream.flush():
                spoken_ms += frame.duration_ms
                yield frame
        self._mark_words(text, spoken_ms, on_mark)

    async def aclose(self) -> None:
        """Stop accepting work. The voice itself belongs to the pool."""
        self._closed = True

    # -- internals ---------------------------------------------------------

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TTS, "provider is closed")

    def _open(self, chunk: Any) -> PcmStream:
        """The voice decides its own rate, so the resampler starts on chunk one."""
        return PcmStream(
            source_rate=int(chunk.sample_rate),
            target_rate=self._sample_rate,
            chunk_ms=self._chunk_ms,
        )

    def _mark_words(self, text: str, spoken_ms: float, on_mark: MarkSink | None) -> None:
        """Place the words once the phrase has been measured.

        The voice reports phoneme alignments, not word ones, and espeak merges
        neighbouring short words into a single phonetic group - so the groups do
        not line up with the words of the text and cannot be used. The measured
        duration shared out by word length drifts slightly instead of landing on
        the wrong word, which is the failure that matters to a reader.

        Nothing is emitted until synthesis ends, because the total is what the
        layout needs; the voice is fast enough that this costs a fraction of a
        second at the start of the phrase.
        """
        if on_mark is None or spoken_ms <= 0:
            return
        for mark in lay_out(text, spoken_ms):
            on_mark(mark)

    def _produce(self, text: str, speed: float, emit: Emit) -> None:
        """Run Piper and hand each sentence to the loop. Runs in a thread."""
        try:
            voice = self._pool.acquire()
            for chunk in voice.synthesize(text, syn_config=self._pool.synthesis_config(speed)):
                emit(chunk)
        except ProviderError as error:
            emit(error)
        except Exception as error:
            emit(ProviderError(ServiceKind.TTS, f"synthesis failed: {error}"))


def _pcm_of(chunk: Any) -> bytes:
    """The chunk's audio as int16 mono, whatever shape the voice used."""
    return to_mono_pcm(bytes(chunk.audio_int16_bytes), int(chunk.sample_channels))
