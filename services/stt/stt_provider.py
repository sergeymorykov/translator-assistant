"""Speech recognition protocol.

Recognition is streaming: a provider yields hypotheses while it works, so the
translation stage can start before the utterance is fully transcribed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from core.models.audio import AudioFrame
from core.models.enums import Language


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptChunk:
    """One recognition result, intermediate or final."""

    text: str
    confidence: float
    is_final: bool


@runtime_checkable
class PreloadableProvider(Protocol):
    """A provider with something heavy to load before the first utterance.

    Optional: a provider that is ready immediately simply does not implement it.
    """

    async def preload(self) -> bool:
        """Load and warm up. False when the engine is unavailable."""
        ...


@runtime_checkable
class SpeechToTextProvider(Protocol):
    """Turns captured audio into text.

    One instance serves one language, so the two pipelines use two instances.
    """

    @property
    def language(self) -> Language:
        """Language this instance recognizes."""
        ...

    def transcribe(self, frame: AudioFrame) -> AsyncIterator[TranscriptChunk]:
        """Stream hypotheses for one utterance, ending with a final chunk."""
        ...

    async def aclose(self) -> None:
        """Release the underlying model or connection."""
        ...
