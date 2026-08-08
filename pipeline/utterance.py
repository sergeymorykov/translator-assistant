"""Processing of a single utterance: recognition, translation, synthesis.

Kept apart from the controller so that the controller stays about lifecycle and
this module stays about one utterance travelling through one pipeline.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId
from core.events.prompter import (
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechAudioChunkReady,
    SpeechSynthesisCompleted,
    SpeechSynthesisStarted,
)
from core.events.stt import TranscriptFinalized, TranscriptionStarted, TranscriptPartial
from core.events.translation import (
    TranslationCompleted,
    TranslationPartial,
    TranslationSkipped,
    TranslationStarted,
)
from core.models.conversation import ConversationWindow
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from pipeline.failure_reporter import FailureReporter
from services.errors import ProviderError
from services.stt.stt_provider import SpeechToTextProvider
from services.translation.translator import TranslationProvider
from services.tts.tts_provider import TextToSpeechProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Recognized:
    """Result of the recognition stage."""

    text: str
    confidence: float


class UtteranceProcessor:
    """Runs one utterance through the stages its pipeline needs."""

    def __init__(
        self,
        bus: EventBus,
        *,
        stt: SpeechToTextProvider,
        translator: TranslationProvider,
        tts: TextToSpeechProvider | None,
        degradation: DegradationPolicy,
    ) -> None:
        self._bus = bus
        self._stt = stt
        self._translator = translator
        self._tts = tts
        self._degradation = degradation
        self._degrade = FailureReporter(bus, degradation).report
        """Every stage degrades the same way, so it is the reporter's own method."""

    async def recognize(self, event: UtteranceCaptured) -> Recognized | None:
        """Stream recognition. Returns ``None`` when nothing usable came out."""
        pipeline = _require_pipeline(event.pipeline)
        cid = event.correlation_id
        self._bus.publish(
            TranscriptionStarted(
                correlation_id=cid, pipeline=pipeline, language=self._stt.language
            )
        )
        try:
            final = await self._stream_transcript(event, cid, pipeline)
        except ProviderError as error:
            self._degrade(ServiceKind.STT, error, correlation_id=cid, pipeline=pipeline)
            return None
        if final is None:
            return None
        self._degradation.on_success(ServiceKind.STT)
        self._bus.publish(
            TranscriptFinalized(
                correlation_id=cid,
                pipeline=pipeline,
                text=final.text,
                language=self._stt.language,
                confidence=final.confidence,
                duration_ms=event.frame.duration_ms,
            )
        )
        return final

    async def _stream_transcript(
        self, event: UtteranceCaptured, cid: UUID, pipeline: PipelineId
    ) -> Recognized | None:
        """Consume the whole stream, keeping the final chunk.

        Deliberately not returning early on the final chunk: leaving an async
        generator half-consumed makes Python close it mid-flight, which strands
        the recognizer's worker thread.
        """
        final: Recognized | None = None
        async for chunk in self._stt.transcribe(event.frame):
            if chunk.is_final:
                final = Recognized(text=chunk.text, confidence=chunk.confidence)
                continue
            self._bus.publish(
                TranscriptPartial(
                    correlation_id=cid,
                    pipeline=pipeline,
                    text=chunk.text,
                    language=self._stt.language,
                    confidence=chunk.confidence,
                )
            )
        return final

    async def translate(
        self,
        recognized: Recognized,
        *,
        correlation_id: UUID,
        pipeline: PipelineId,
        context: ConversationWindow,
    ) -> str | None:
        """Stream translation. Returns ``None`` when the original must be shown."""
        source, target = pipeline.source_language, pipeline.target_language
        self._bus.publish(
            TranslationStarted(
                correlation_id=correlation_id,
                pipeline=pipeline,
                source_language=source,
                target_language=target,
            )
        )
        try:
            translated = await self._stream_translation(
                recognized.text, correlation_id, pipeline, context
            )
        except ProviderError as error:
            self._on_translation_failure(error, recognized, correlation_id, pipeline)
            return None
        self._degradation.on_success(ServiceKind.TRANSLATION)
        self._bus.publish(
            TranslationCompleted(
                correlation_id=correlation_id,
                pipeline=pipeline,
                source_text=recognized.text,
                translated_text=translated,
                source_language=source,
                target_language=target,
                confidence=recognized.confidence,
            )
        )
        return translated

    async def _stream_translation(
        self,
        text: str,
        correlation_id: UUID,
        pipeline: PipelineId,
        context: ConversationWindow,
    ) -> str:
        """Publish each delta as it arrives and return the assembled text."""
        parts: list[str] = []
        async for delta in self._translator.translate(
            text,
            source_language=pipeline.source_language,
            target_language=pipeline.target_language,
            context=context,
        ):
            parts.append(delta)
            self._bus.publish(
                TranslationPartial(
                    correlation_id=correlation_id,
                    pipeline=pipeline,
                    text_delta=delta,
                    text_so_far="".join(parts),
                )
            )
        return "".join(parts)

    def _on_translation_failure(
        self,
        error: ProviderError,
        recognized: Recognized,
        correlation_id: UUID,
        pipeline: PipelineId,
    ) -> None:
        """Degraded mode: show the recognized text instead of a translation."""
        self._degrade(
            ServiceKind.TRANSLATION, error, correlation_id=correlation_id, pipeline=pipeline
        )
        self._bus.publish(
            TranslationSkipped(
                correlation_id=correlation_id,
                pipeline=pipeline,
                source_text=recognized.text,
                source_language=pipeline.source_language,
                reason=error.message,
                confidence=recognized.confidence,
            )
        )

    async def speak(
        self,
        text: str,
        *,
        correlation_id: UUID,
        pipeline: PipelineId,
        on_chunk: Callable[[float], None] | None = None,
        speed: float = 1.0,
    ) -> bool:
        """Synthesize and stream the prompt into the headphones.

        Playback is announced on the first chunk, never after the whole phrase.
        ``on_chunk`` reports progress so an interrupted phrase stays measurable.
        Returns False when synthesis was unavailable.
        """
        if self._tts is None:
            return False
        self._bus.publish(
            SpeechSynthesisStarted(correlation_id=correlation_id, pipeline=pipeline, text=text)
        )
        try:
            played_ms, chunks = await self._stream_speech(
                text, correlation_id, pipeline, on_chunk, speed
            )
        except ProviderError as error:
            self._degrade(
                ServiceKind.TTS, error, correlation_id=correlation_id, pipeline=pipeline
            )
            return False
        self._degradation.on_success(ServiceKind.TTS)
        self._announce_spoken(correlation_id, pipeline, played_ms, chunks)
        return True

    def _announce_spoken(
        self, correlation_id: UUID, pipeline: PipelineId, played_ms: float, chunks: int
    ) -> None:
        """Report a phrase that was spoken in full, rather than interrupted."""
        self._bus.publish(
            SpeechSynthesisCompleted(
                correlation_id=correlation_id,
                pipeline=pipeline,
                duration_ms=played_ms,
                chunk_count=chunks,
            )
        )
        self._bus.publish(
            PrompterPlaybackFinished(
                correlation_id=correlation_id, pipeline=pipeline, played_ms=played_ms
            )
        )

    async def _stream_speech(
        self,
        text: str,
        correlation_id: UUID,
        pipeline: PipelineId,
        on_chunk: Callable[[float], None] | None,
        speed: float,
    ) -> tuple[float, int]:
        """Publish audio chunks as they are generated, announcing the first one."""
        assert self._tts is not None
        played_ms = 0.0
        chunks = 0
        async for frame in self._tts.synthesize(text, speed=speed):
            if chunks == 0:
                self._bus.publish(
                    PrompterPlaybackStarted(
                        correlation_id=correlation_id, pipeline=pipeline, text=text
                    )
                )
            chunks += 1
            played_ms += frame.duration_ms
            if on_chunk is not None:
                on_chunk(frame.duration_ms)
            self._bus.publish(
                SpeechAudioChunkReady(
                    correlation_id=correlation_id, pipeline=pipeline, frame=frame
                )
            )
        return played_ms, chunks

def _require_pipeline(pipeline: PipelineId | None) -> PipelineId:
    """Utterances always belong to a pipeline."""
    if pipeline is None:
        raise ValueError("utterance events must belong to a pipeline")
    return pipeline
