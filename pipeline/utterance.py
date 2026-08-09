"""Processing of a single utterance: recognition, translation, synthesis.

Kept apart from the controller so that the controller stays about lifecycle and
this module stays about one utterance travelling through one pipeline.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from config import settings
from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId
from core.events.stt import TranscriptFinalized, TranscriptionStarted, TranscriptPartial
from core.events.translation import (
    TranslationCompleted,
    TranslationPartial,
    TranslationSkipped,
    TranslationStarted,
)
from core.logging_setup import log_context
from core.models.conversation import ConversationWindow
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from pipeline.failure_reporter import FailureReporter
from pipeline.playback_clock import PlaybackClock
from pipeline.synthesis import SpeechStage
from services.errors import ProviderError
from services.stt.stt_provider import SpeechToTextProvider
from services.translation.translator import TranslationProvider
from services.tts.tts_provider import MarkSink, TextToSpeechProvider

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
        min_confidence: float = settings.MIN_TRANSCRIPT_CONFIDENCE,
    ) -> None:
        self._bus = bus
        self._stt = stt
        self._translator = translator
        self._min_confidence = min_confidence
        self._degradation = degradation
        self._degrade = FailureReporter(bus, degradation).report
        """Every stage degrades the same way, so it is the reporter's own method."""
        self._speech = SpeechStage(bus, tts=tts, degradation=degradation)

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
        if final is None or not self._is_trustworthy(final, cid, pipeline):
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

    def _is_trustworthy(self, final: Recognized, cid: UUID, pipeline: PipelineId) -> bool:
        """Whether the transcript is worth acting on.

        A quiet loopback made recognition produce "You" and it was recorded as
        something the other participant said. It scored 43%, where real speech
        in the same runs scored 62 to 92, so the threshold separates them - with
        less margin than is comfortable, which is why it is a setting.

        This catches one kind of invention, not all of them: the same recognizer
        also produces "Продолжение следует..." from silence and scores it 89%,
        confidently. Only keeping silence away from it deals with that.
        """
        if final.confidence >= self._min_confidence:
            return True
        logger.info(
            "Discarding a transcript scored %.0f%%: %r",
            final.confidence * 100,
            final.text[:60],
            extra=log_context(pipeline=pipeline, correlation_id=cid),
        )
        return False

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
        clock: PlaybackClock | None = None,
        on_mark: MarkSink | None = None,
        speed: float = 1.0,
    ) -> bool:
        """Speak the prompt. False when synthesis was unavailable."""
        return await self._speech.speak(
            text,
            correlation_id=correlation_id,
            pipeline=pipeline,
            clock=clock,
            on_mark=on_mark,
            speed=speed,
        )


def build_processors(
    bus: EventBus,
    *,
    inbound_stt: SpeechToTextProvider,
    outbound_stt: SpeechToTextProvider,
    translator: TranslationProvider,
    tts: TextToSpeechProvider,
    degradation: DegradationPolicy,
) -> dict[PipelineId, UtteranceProcessor]:
    """One processor per pipeline.

    Only the outbound one is given a voice: understanding the other participant
    never synthesizes anything. A reply suggested for them is spoken through the
    outbound processor, because it is the user who will say it.
    """
    return {
        PipelineId.INBOUND: UtteranceProcessor(
            bus, stt=inbound_stt, translator=translator, tts=None, degradation=degradation
        ),
        PipelineId.OUTBOUND: UtteranceProcessor(
            bus, stt=outbound_stt, translator=translator, tts=tts, degradation=degradation
        ),
    }


def _require_pipeline(pipeline: PipelineId | None) -> PipelineId:
    """Utterances always belong to a pipeline."""
    if pipeline is None:
        raise ValueError("utterance events must belong to a pipeline")
    return pipeline
