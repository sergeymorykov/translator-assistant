"""Latency monitor.

The two second budget is the headline requirement of the project, so every
stage is measured rather than estimated. Stages are recognized by their start
and end events, and the end to end time is taken from ``UtteranceCompleted``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from uuid import UUID

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import SpeechEnded, SpeechStarted, UtteranceCaptured
from core.events.base import Event, PipelineId
from core.events.prompter import (
    PlaybackCancelled,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechSynthesisCompleted,
    SpeechSynthesisStarted,
)
from core.events.stt import TranscriptFinalized, TranscriptionStarted
from core.events.system import (
    LatencyBudgetExceeded,
    LatencyMeasured,
    UtteranceCompleted,
)
from core.events.translation import (
    TranslationCompleted,
    TranslationSkipped,
    TranslationStarted,
)
from core.logging_setup import event_context
from core.models.latency import LatencySample, PipelineStage

logger = logging.getLogger(__name__)

_STAGE_START: dict[type[Event], PipelineStage] = {
    SpeechStarted: PipelineStage.AUDIO_CAPTURE,
    TranscriptionStarted: PipelineStage.STT,
    TranslationStarted: PipelineStage.TRANSLATION,
    SpeechSynthesisStarted: PipelineStage.TTS,
    PrompterPlaybackStarted: PipelineStage.PLAYBACK,
}

_RESULT_READY = (TranslationCompleted, TranslationSkipped, PrompterPlaybackStarted)
"""Events that mean the user has what they were waiting for.

They arrive in this order, each replacing the previous one: the text appears,
and when the prompter speaks, the voice starting is the last thing waited for.
"""

_STAGE_END: dict[type[Event], PipelineStage] = {
    UtteranceCaptured: PipelineStage.AUDIO_CAPTURE,
    TranscriptFinalized: PipelineStage.STT,
    TranslationCompleted: PipelineStage.TRANSLATION,
    TranslationSkipped: PipelineStage.TRANSLATION,
    SpeechSynthesisCompleted: PipelineStage.TTS,
    PrompterPlaybackFinished: PipelineStage.PLAYBACK,
    PlaybackCancelled: PipelineStage.PLAYBACK,
}


@dataclass(slots=True)
class _Track:
    """Timings collected for a single utterance."""

    pipeline: PipelineId
    first_seen: float
    last_seen: float
    speech_ended: float | None = None
    result_ready: float | None = None
    started: dict[PipelineStage, float] = field(default_factory=dict)
    samples: list[LatencySample] = field(default_factory=list)

    @property
    def waiting_started(self) -> float:
        """When the user began waiting for a result.

        Not when they began speaking: the two second budget is about the pause
        after an utterance, and a long sentence would otherwise be reported as
        a violation no matter how fast the processing was.
        """
        return self.speech_ended if self.speech_ended is not None else self.first_seen

    def waiting_ended(self, completed_at: float) -> float:
        """When the user stopped waiting, which is not when the phrase ended.

        The wait is over once the translation is on screen and, for the prompter,
        once the voice has begun. Listening to the rest of a four second phrase
        is not waiting for it, and measuring to the last block would report every
        spoken prompt as a budget violation.
        """
        return self.result_ready if self.result_ready is not None else completed_at


class LatencyMonitor:
    """Measures every stage and reports budget violations."""

    def __init__(
        self,
        bus: EventBus,
        *,
        budget_ms: float = settings.TARGET_LATENCY_MS,
        sample_ttl_ms: float = settings.LATENCY_SAMPLE_TTL_MS,
    ) -> None:
        self._bus = bus
        self._budget_ms = budget_ms
        self._sample_ttl_ms = sample_ttl_ms
        self._tracks: dict[UUID, _Track] = {}
        self._subscription: Subscription | None = None

    @property
    def tracked_count(self) -> int:
        """Number of utterances currently being measured."""
        return len(self._tracks)

    def samples_for(self, correlation_id: UUID) -> tuple[LatencySample, ...]:
        """Stage timings collected so far for one utterance."""
        track = self._tracks.get(correlation_id)
        return () if track is None else tuple(track.samples)

    def start(self) -> None:
        """Subscribe to every event of both pipelines."""
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                Event, self._on_event, policy=OverflowPolicy.UNBOUNDED
            )

    def stop(self) -> None:
        """Unsubscribe and forget pending measurements."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None
        self._tracks.clear()

    async def _on_event(self, event: Event) -> None:
        if event.pipeline is None or isinstance(event, LatencyMeasured | LatencyBudgetExceeded):
            return
        track = self._touch(event)
        if isinstance(event, SpeechEnded):
            track.speech_ended = event.created_at
        if isinstance(event, _RESULT_READY):
            track.result_ready = event.created_at
        stage = _STAGE_START.get(type(event))
        if stage is not None:
            track.started.setdefault(stage, event.created_at)
        stage = _STAGE_END.get(type(event))
        if stage is not None:
            self._close_stage(track, stage, event)
        if isinstance(event, UtteranceCompleted):
            self._finish(track, event)
        self._evict(event.created_at)

    def _touch(self, event: Event) -> _Track:
        track = self._tracks.get(event.correlation_id)
        if track is None:
            assert event.pipeline is not None
            track = _Track(
                pipeline=event.pipeline,
                first_seen=event.created_at,
                last_seen=event.created_at,
            )
            self._tracks[event.correlation_id] = track
        track.last_seen = max(track.last_seen, event.created_at)
        return track

    def _close_stage(self, track: _Track, stage: PipelineStage, event: Event) -> None:
        started = track.started.pop(stage, None)
        if started is None:
            return
        elapsed_ms = (event.created_at - started) * 1000.0
        track.samples.append(
            LatencySample(
                correlation_id=event.correlation_id,
                pipeline=track.pipeline,
                stage=stage,
                elapsed_ms=elapsed_ms,
            )
        )
        self._bus.publish(
            LatencyMeasured(
                correlation_id=event.correlation_id,
                pipeline=track.pipeline,
                stage=stage,
                elapsed_ms=elapsed_ms,
            )
        )

    def _finish(self, track: _Track, event: UtteranceCompleted) -> None:
        """Publish the end to end figure.

        A budget warning is only raised for utterances that produced something:
        a burst of noise that recognition discarded says nothing about speed,
        and warning about it would train the user to ignore the indicator.
        """
        total_ms = (track.waiting_ended(event.created_at) - track.waiting_started) * 1000.0
        self._bus.publish(
            LatencyMeasured(
                correlation_id=event.correlation_id,
                pipeline=track.pipeline,
                stage=PipelineStage.END_TO_END,
                elapsed_ms=total_ms,
            )
        )
        if total_ms > self._budget_ms and event.succeeded:
            slowest = self._slowest(track)
            logger.warning(
                "Latency budget exceeded: %.0f ms, slowest stage %s",
                total_ms,
                slowest.value,
                extra=event_context(event),
            )
            self._bus.publish(
                LatencyBudgetExceeded(
                    correlation_id=event.correlation_id,
                    pipeline=track.pipeline,
                    total_ms=total_ms,
                    budget_ms=self._budget_ms,
                    slowest_stage=slowest,
                )
            )
        del self._tracks[event.correlation_id]

    @staticmethod
    def _slowest(track: _Track) -> PipelineStage:
        if not track.samples:
            return PipelineStage.END_TO_END
        return max(track.samples, key=lambda sample: sample.elapsed_ms).stage

    def _evict(self, now: float) -> None:
        """Drop utterances that never completed, so the monitor cannot leak."""
        deadline = now - self._sample_ttl_ms / 1000.0
        stale = [key for key, track in self._tracks.items() if track.last_seen < deadline]
        for key in stale:
            del self._tracks[key]
        if stale:
            logger.debug("Evicted %d stale latency track(s)", len(stale))
