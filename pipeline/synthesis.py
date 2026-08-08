"""The speaking stage of an utterance.

Split out of :mod:`pipeline.utterance` because it is the one stage that outlives
its own loop: recognition and translation are done when their streams end, while
a phrase is still being heard long after the last block was generated. That
distinction brings a clock, a wait and word timings with it, which is more than
belongs beside the other two stages.
"""

from __future__ import annotations

import logging
from uuid import UUID

from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.prompter import (
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechAudioChunkReady,
    SpeechSynthesisCompleted,
    SpeechSynthesisStarted,
)
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from pipeline.failure_reporter import FailureReporter
from pipeline.playback_clock import PlaybackClock
from services.errors import ProviderError
from services.tts.tts_provider import MarkSink, TextToSpeechProvider

logger = logging.getLogger(__name__)


class SpeechStage:
    """Turns the English prompt into sound in the user's headphones."""

    def __init__(
        self,
        bus: EventBus,
        *,
        tts: TextToSpeechProvider | None,
        degradation: DegradationPolicy,
    ) -> None:
        self._bus = bus
        self._tts = tts
        self._degradation = degradation
        self._degrade = FailureReporter(bus, degradation).report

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
        """Synthesize and stream the prompt into the headphones.

        Playback is announced on the first chunk, never after the whole phrase.
        ``clock`` tracks how much of it has been heard, ``on_mark`` where each
        word falls so it can be highlighted when heard.
        Returns False when synthesis was unavailable.
        """
        if self._tts is None:
            return False
        self._bus.publish(
            SpeechSynthesisStarted(correlation_id=correlation_id, pipeline=pipeline, text=text)
        )
        clock = clock if clock is not None else PlaybackClock()
        try:
            chunks = await self._stream(text, correlation_id, pipeline, clock, on_mark, speed)
        except ProviderError as error:
            self._degrade(
                ServiceKind.TTS, error, correlation_id=correlation_id, pipeline=pipeline
            )
            return False
        self._degradation.on_success(ServiceKind.TTS)
        await self._announce(correlation_id, pipeline, clock, chunks)
        return True

    async def _announce(
        self, correlation_id: UUID, pipeline: PipelineId, clock: PlaybackClock, chunks: int
    ) -> None:
        """Report synthesis at once, and playback once the sound has ended.

        The two are separate moments: a voice faster than realtime finishes
        generating a phrase long before the headphones finish playing it, and
        calling that "played" is what would leave barge-in with nothing to
        interrupt for the rest of the phrase.
        """
        self._bus.publish(
            SpeechSynthesisCompleted(
                correlation_id=correlation_id,
                pipeline=pipeline,
                duration_ms=clock.produced_ms,
                chunk_count=chunks,
            )
        )
        await clock.wait_out()
        self._bus.publish(
            PrompterPlaybackFinished(
                correlation_id=correlation_id, pipeline=pipeline, played_ms=clock.produced_ms
            )
        )

    async def _stream(
        self,
        text: str,
        correlation_id: UUID,
        pipeline: PipelineId,
        clock: PlaybackClock,
        on_mark: MarkSink | None,
        speed: float,
    ) -> int:
        """Publish audio chunks as they are generated, announcing the first one."""
        assert self._tts is not None
        chunks = 0
        async for frame in self._tts.synthesize(text, speed=speed, on_mark=on_mark):
            if chunks == 0:
                self._bus.publish(
                    PrompterPlaybackStarted(
                        correlation_id=correlation_id, pipeline=pipeline, text=text
                    )
                )
            chunks += 1
            clock.add(frame.duration_ms)
            self._bus.publish(
                SpeechAudioChunkReady(
                    correlation_id=correlation_id, pipeline=pipeline, frame=frame
                )
            )
        return chunks
