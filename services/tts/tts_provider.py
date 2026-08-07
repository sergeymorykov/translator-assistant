"""Speech synthesis protocol.

Synthesis is always streaming: the protocol can only yield chunks, so a provider
that returns a finished audio file cannot satisfy it. Playback starts on the
first chunk, which is what keeps the prompter inside the latency budget.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from core.models.audio import AudioFrame
from core.models.enums import Language


@runtime_checkable
class TextToSpeechProvider(Protocol):
    """Turns the English prompt into audio for the user headphones."""

    @property
    def language(self) -> Language:
        """Language this instance speaks."""
        ...

    def synthesize(self, text: str, *, speed: float = 1.0) -> AsyncIterator[AudioFrame]:
        """Stream synthesized audio chunks as they are generated."""
        ...

    async def aclose(self) -> None:
        """Release the underlying voice model."""
        ...
