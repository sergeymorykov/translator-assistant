"""Recognition that can be told what it heard.

Typed input has to reach the pipeline the same way speech does, otherwise it
would bypass the controller and test nothing. So instead of replacing the
recognizer, this wraps it: when a phrase has been queued it is returned as if
recognized, and everything else is delegated to the real engine.

That keeps one code path for typed and spoken input, with any provider behind
it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import AsyncIterator, Iterable

from core.models.audio import AudioFrame
from core.models.enums import Language
from services.stt.stt_provider import SpeechToTextProvider, TranscriptChunk

_SCRIPTED_CONFIDENCE = 1.0
"""Typed text was not heard, so there is nothing to be unsure about."""


class ScriptedSpeechToTextProvider:
    """Returns queued phrases first, then falls back to real recognition."""

    def __init__(
        self,
        language: Language,
        fallback: SpeechToTextProvider,
        *,
        transcripts: Iterable[str] = (),
    ) -> None:
        self._language = language
        self._fallback = fallback
        self._script: deque[str] = deque(transcripts)

    @property
    def language(self) -> Language:
        """Language this instance recognizes."""
        return self._language

    @property
    def pending(self) -> int:
        """How many typed phrases are still queued."""
        return len(self._script)

    def push(self, text: str) -> None:
        """Queue a phrase to be returned instead of recognizing the next audio."""
        self._script.append(text)

    async def preload(self) -> bool:
        """Warm up the wrapped recognizer.

        Without this the model would load during the first real utterance,
        adding its whole load time to that phrase.
        """
        preload = getattr(self._fallback, "preload", None)
        if preload is None:
            return True
        loaded: bool = await preload()
        return loaded

    async def transcribe(self, frame: AudioFrame) -> AsyncIterator[TranscriptChunk]:
        """Yield the queued phrase, or hand the audio to the real recognizer."""
        if not self._script:
            async for chunk in self._fallback.transcribe(frame):
                yield chunk
            return
        text = self._script.popleft()
        words = text.split()
        for index in range(1, len(words)):
            yield TranscriptChunk(
                text=" ".join(words[:index]),
                confidence=_SCRIPTED_CONFIDENCE,
                is_final=False,
            )
        yield TranscriptChunk(text=text, confidence=_SCRIPTED_CONFIDENCE, is_final=True)

    async def aclose(self) -> None:
        """Release the wrapped recognizer."""
        self._script.clear()
        await self._fallback.aclose()
