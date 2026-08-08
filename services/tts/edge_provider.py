"""Speech synthesis with the online Edge voices.

The voices are noticeably more natural than a local one, which is why this
engine exists at all. The price is a network round trip inside the latency
budget and a dependency on the meeting network staying usable, so it is the
alternative rather than the default.

The service streams MP3 while it generates, so playback still starts on the
first block; :class:`~services.tts.mp3_stream.Mp3Stream` does the decoding.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

from config import settings
from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.health import ServiceKind
from core.models.speech import WordMark
from services.errors import ProviderError, ProviderUnavailableError
from services.tts.mp3_stream import Mp3Stream
from services.tts.tts_provider import MarkSink
from services.tts.word_marks import locate

VoiceStreamFactory = Callable[[str, str, str], Any]
"""``(text, voice, rate) -> object with an async ``stream()``.``"""

_TICKS_PER_MS = 10_000.0
"""The service counts in 100 ns ticks."""


class EdgeTextToSpeechProvider:
    """Speaks the English prompt with an online neural voice."""

    def __init__(
        self,
        *,
        voice: str = settings.EDGE_VOICE,
        language: Language = Language.EN,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        chunk_ms: float = settings.TTS_CHUNK_MS,
        factory: VoiceStreamFactory | None = None,
    ) -> None:
        self._voice = voice
        self._language = language
        self._sample_rate = sample_rate
        self._chunk_ms = chunk_ms
        self._factory = factory
        self._closed = False

    @property
    def language(self) -> Language:
        """Language this instance speaks."""
        return self._language

    @property
    def voice(self) -> str:
        """The voice this instance speaks with."""
        return self._voice

    async def synthesize(
        self, text: str, *, speed: float = 1.0, on_mark: MarkSink | None = None
    ) -> AsyncIterator[AudioFrame]:
        """Stream playback blocks as the service produces them."""
        self._guard()
        if speed <= 0:
            raise ValueError("speed must be positive")
        if not text.strip():
            return
        session = self._acquire()(text, self._voice, _rate(speed))
        decoder = Mp3Stream(target_rate=self._sample_rate, chunk_ms=self._chunk_ms)
        marks = _WordMarks(text, on_mark)
        async for data in self._audio(session, marks):
            for frame in decoder.feed(data):
                yield frame
        for frame in decoder.flush():
            yield frame
        if decoder.is_silent:
            # Silence would look like a spoken phrase to the pipeline, and the
            # user would wait for a voice that never comes.
            raise ProviderError(ServiceKind.TTS, "the voice returned no audio")

    async def aclose(self) -> None:
        """Stop accepting work; each phrase owns its own connection."""
        self._closed = True

    # -- internals ---------------------------------------------------------

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TTS, "provider is closed")

    def _acquire(self) -> VoiceStreamFactory:
        """Build the factory on first use, so a missing package fails at runtime."""
        if self._factory is not None:
            return self._factory
        try:
            from edge_tts import Communicate
        except ImportError as error:
            raise ProviderUnavailableError(
                ServiceKind.TTS,
                'the online voice needs edge-tts; install it with pip install -e ".[edge]"',
            ) from error
        self._factory = lambda text, voice, rate: Communicate(text, voice, rate=rate)
        return self._factory

    async def _audio(self, session: Any, marks: _WordMarks) -> AsyncIterator[bytes]:
        """The audio parts of the reply; the rest is the word timings."""
        try:
            async for item in session.stream():
                if item.get("type") == "audio" and item.get("data"):
                    yield bytes(item["data"])
                elif item.get("type") == "WordBoundary":
                    marks.take(item)
        except ProviderError:
            raise
        except Exception as error:
            raise ProviderError(ServiceKind.TTS, f"synthesis failed: {error}") from error


class _WordMarks:
    """Turns the service's word boundaries into marks on our own text.

    The service reports which word it is speaking and when, but not where that
    word sits in the phrase; the search moves forward so that a repeated word
    resolves to the occurrence being spoken rather than the first one.

    Boundaries arrive ahead of the audio they describe, which is exactly what
    the highlighting needs, so they are passed on as they come.
    """

    __slots__ = ("_cursor", "_index", "_phrase", "_sink")

    def __init__(self, phrase: str, sink: MarkSink | None) -> None:
        self._phrase = phrase
        self._sink = sink
        self._cursor = 0
        self._index = 0

    def take(self, boundary: dict[str, Any]) -> None:
        """Record one boundary, ignoring a word we cannot place in the text."""
        if self._sink is None:
            return
        span = locate(self._phrase, str(boundary.get("text", "")), after=self._cursor)
        duration_ms = float(boundary.get("duration", 0)) / _TICKS_PER_MS
        if span is None or duration_ms <= 0:
            return
        self._cursor = span[1]
        self._sink(
            WordMark(
                index=self._index,
                start=span[0],
                end=span[1],
                offset_ms=float(boundary.get("offset", 0)) / _TICKS_PER_MS,
                duration_ms=duration_ms,
            )
        )
        self._index += 1


def _rate(speed: float) -> str:
    """Edge takes a percentage relative to the voice's own tempo."""
    return f"{round((speed - 1.0) * 100):+d}%"
