"""Deterministic speech recognition provider.

Used for tests and for running the whole application without Whisper installed.
It is a real implementation, not a stub: it streams partial hypotheses word by
word and ends with a final chunk, exactly like the Whisper provider will.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Iterable

from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError
from services.stt.stt_provider import TranscriptChunk


class MockSpeechToTextProvider:
    """Replays a scripted list of transcripts.

    When the script runs out, the utterance duration is described instead, so
    the provider always produces something usable.
    """

    def __init__(
        self,
        language: Language,
        *,
        transcripts: Iterable[str] = (),
        confidence: float = 0.95,
        chunk_delay: float = 0.0,
        available: bool = True,
    ) -> None:
        self._language = language
        self._script: deque[str] = deque(transcripts)
        self._confidence = confidence
        self._chunk_delay = chunk_delay
        self._available = available
        self._closed = False

    @property
    def language(self) -> Language:
        """Language this instance recognizes."""
        return self._language

    def set_available(self, available: bool) -> None:
        """Simulate the engine becoming unavailable or recovering."""
        self._available = available

    def push(self, text: str) -> None:
        """Append one transcript to the script."""
        self._script.append(text)

    async def transcribe(self, frame: AudioFrame) -> AsyncIterator[TranscriptChunk]:
        """Stream word by word hypotheses, then the final transcript."""
        self._guard()
        text = self._script.popleft() if self._script else _describe(frame)
        words = text.split()
        spoken: list[str] = []
        for word in words[:-1]:
            spoken.append(word)
            await self._pause()
            yield TranscriptChunk(
                text=" ".join(spoken), confidence=self._confidence, is_final=False
            )
        await self._pause()
        yield TranscriptChunk(text=text, confidence=self._confidence, is_final=True)

    async def aclose(self) -> None:
        """Mark the provider as closed."""
        self._closed = True

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.STT, "provider is closed")
        if not self._available:
            raise ProviderUnavailableError(ServiceKind.STT, "recognition engine is offline")

    async def _pause(self) -> None:
        if self._chunk_delay:
            await asyncio.sleep(self._chunk_delay)


def _describe(frame: AudioFrame) -> str:
    """Fallback transcript derived from the audio itself."""
    return f"utterance of {frame.duration_ms:.0f} ms"
