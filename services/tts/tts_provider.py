"""Speech synthesis protocol.

Synthesis is always streaming: the protocol can only yield chunks, so a provider
that returns a finished audio file cannot satisfy it. Playback starts on the
first chunk, which is what keeps the prompter inside the latency budget.

Word timings travel beside the audio rather than inside it. Reporting them
through a callback keeps the stream a stream of audio, leaves a provider that
has no timings free to say nothing, and matches how progress is already reported
out of ``UtteranceProcessor.speak``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Protocol, runtime_checkable

from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.speech import WordMark

MarkSink = Callable[[WordMark], None]
"""Receives each word of the phrase once its place in the audio is known."""


@runtime_checkable
class TextToSpeechProvider(Protocol):
    """Turns the English prompt into audio for the user headphones."""

    @property
    def language(self) -> Language:
        """Language this instance speaks."""
        ...

    def synthesize(
        self, text: str, *, speed: float = 1.0, on_mark: MarkSink | None = None
    ) -> AsyncIterator[AudioFrame]:
        """Stream synthesized audio chunks as they are generated.

        ``on_mark`` is offered every word the provider can place in time; one
        that cannot place any simply never calls it, and the prompt is then
        shown without a moving highlight.
        """
        ...

    async def aclose(self) -> None:
        """Release the underlying voice model."""
        ...
