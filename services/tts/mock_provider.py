"""Deterministic speech synthesis provider.

Generates a real PCM tone whose length depends on the text, split into small
chunks. Streaming behaviour is what matters here: a test can assert that
playback could start long before synthesis finished.

Two knobs control time, and they are not interchangeable. ``chunk_delay`` is how
slowly the engine generates, which is what tells a fast local voice apart from
one that streams over a network. ``ms_per_character`` is how long the result
takes to say, and since playback is now paced by a real clock, that is what a
test actually waits through - so a test that does not care about the length of a
phrase should shorten it rather than sit through a realistic one.
"""

from __future__ import annotations

import asyncio
import math
import struct
from collections.abc import AsyncIterator

from config import settings
from core.models.audio import AudioFrame, SampleFormat
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError
from services.tts.tts_provider import MarkSink
from services.tts.word_marks import lay_out

_MS_PER_CHARACTER = 60.0
_MIN_CHARACTERS = 2.0
"""Even one letter takes a moment to say. Scales with the rate, so shortening a
phrase for a test shortens the floor with it."""
_CHUNK_MS = 20.0
_TONE_HZ = 220.0
_AMPLITUDE = 8000


class MockTextToSpeechProvider:
    """Synthesizes a tone of a plausible length, chunk by chunk."""

    def __init__(
        self,
        *,
        language: Language = Language.EN,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        chunk_delay: float = 0.0,
        ms_per_character: float = _MS_PER_CHARACTER,
        available: bool = True,
    ) -> None:
        self._language = language
        self._sample_rate = sample_rate
        self._chunk_delay = chunk_delay
        self._ms_per_character = ms_per_character
        self._available = available
        self._closed = False
        self.last_speed: float | None = None
        """Tempo of the most recent request, so the wiring can be asserted."""

    @property
    def language(self) -> Language:
        """Language this instance speaks."""
        return self._language

    def set_available(self, available: bool) -> None:
        """Simulate the voice model going down or recovering."""
        self._available = available

    async def synthesize(
        self, text: str, *, speed: float = 1.0, on_mark: MarkSink | None = None
    ) -> AsyncIterator[AudioFrame]:
        """Stream fixed size audio chunks while "generating"."""
        self._guard()
        if speed <= 0:
            raise ValueError("speed must be positive")
        self.last_speed = speed
        total_frames = self._frame_count(text, speed)
        if on_mark is not None:
            # The tone carries no speech, but the marks let the highlighting be
            # exercised without a real voice installed.
            for mark in lay_out(text, total_frames * 1000.0 / self._sample_rate):
                on_mark(mark)
        chunk_frames = max(1, int(self._sample_rate * _CHUNK_MS / 1000))
        for start in range(0, total_frames, chunk_frames):
            if self._chunk_delay:
                await asyncio.sleep(self._chunk_delay)
            count = min(chunk_frames, total_frames - start)
            yield AudioFrame(
                samples=self._tone(start, count),
                sample_rate=self._sample_rate,
                channels=1,
                sample_format=SampleFormat.INT16,
                timestamp=start / self._sample_rate,
            )

    async def aclose(self) -> None:
        """Mark the provider as closed."""
        self._closed = True

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TTS, "provider is closed")
        if not self._available:
            raise ProviderUnavailableError(ServiceKind.TTS, "voice model is unavailable")

    def _frame_count(self, text: str, speed: float) -> int:
        spoken_ms = max(_MIN_CHARACTERS, float(len(text))) * self._ms_per_character
        return int(self._sample_rate * spoken_ms / speed / 1000)

    def _tone(self, start: int, count: int) -> bytes:
        step = 2 * math.pi * _TONE_HZ / self._sample_rate
        return struct.pack(
            f"<{count}h",
            *(int(_AMPLITUDE * math.sin(step * (start + i))) for i in range(count)),
        )
