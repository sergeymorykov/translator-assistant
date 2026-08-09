"""Pipeline controller: the only place that knows what follows what.

The bus delivers events; this controller owns the lifecycle of both pipelines -
start, stop, cancel, replay, state transitions and the per pipeline queues. One
instance serves both, because some decisions cross them: a reply suggested for
the meeting is spoken by the outbound prompter.
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId
from core.events.conversation import ConversationContextChanged
from core.events.prompter import PrompterReplayRequested, StopPlaybackRequested
from core.events.system import SessionStarted, SessionStopped
from core.events.ui import (
    AnswerToggleRequested,
    PrompterSpeedRequested,
    PrompterToggleRequested,
    StartSessionRequested,
    StopSessionRequested,
)
from core.logging_setup import log_context
from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow
from core.models.enums import PipelineState, PlaybackStopReason
from core.models.health import ServiceKind
from pipeline.answering import build_answering, english_of
from pipeline.degradation import DegradationPolicy
from pipeline.lifecycle import PipelineLifecycle
from pipeline.prompter_session import PrompterSession
from pipeline.utterance import Recognized, build_processors
from services.answer.answer_provider import AnswerProvider
from services.meeting import MeetingBrief
from services.stt.stt_provider import SpeechToTextProvider
from services.translation.translator import TranslationProvider
from services.tts.tts_provider import TextToSpeechProvider

logger = logging.getLogger(__name__)


class PipelineController:
    """Owns both pipelines and everything about their lifecycle."""

    def __init__(
        self,
        bus: EventBus,
        *,
        inbound_stt: SpeechToTextProvider,
        outbound_stt: SpeechToTextProvider,
        translator: TranslationProvider,
        tts: TextToSpeechProvider,
        answerer: AnswerProvider | None = None,
        brief: MeetingBrief | None = None,
        prompter_enabled: bool = settings.PROMPTER_ENABLED_BY_DEFAULT,
        prompter_speed: float = settings.PROMPTER_SPEED,
        answers_enabled: bool = settings.ANSWERS_ENABLED_BY_DEFAULT,
        barge_in: bool = settings.BARGE_IN_ENABLED,
    ) -> None:
        self._bus = bus
        self._barge_in_enabled = barge_in
        self._degradation = DegradationPolicy()
        self._answering = build_answering(
            bus,
            answerer=answerer,
            brief=brief,
            degradation=self._degradation,
            enabled=answers_enabled,
        )
        self._prompter = PrompterSession(bus, enabled=prompter_enabled, speed=prompter_speed)
        self._context = ConversationWindow()
        self._subscriptions: list[Subscription] = []
        self._lifecycle = PipelineLifecycle(bus, self._degradation)
        self._queues: dict[PipelineId, asyncio.Queue[UtteranceCaptured]] = {}
        self._workers: dict[PipelineId, asyncio.Task[None]] = {}
        self._processors = build_processors(
            bus,
            inbound_stt=inbound_stt,
            outbound_stt=outbound_stt,
            translator=translator,
            tts=tts,
            degradation=self._degradation,
        )

    # -- introspection -----------------------------------------------------

    def state_of(self, pipeline: PipelineId) -> PipelineState:
        """Current lifecycle state of one pipeline."""
        return self._lifecycle.state_of(pipeline)

    @property
    def prompter_enabled(self) -> bool:
        """Whether the voice prompter may speak."""
        return self._prompter.enabled

    @property
    def is_playing(self) -> bool:
        """Whether the prompter is currently audible."""
        return self._prompter.is_playing

    @property
    def prompter_speed(self) -> float:
        """The tempo the next phrase will be spoken at."""
        return self._prompter.speed

    # -- lifecycle ---------------------------------------------------------

    def attach(self) -> None:
        """Subscribe to the bus. Does not start the pipelines."""
        if self._subscriptions:
            return
        subscribe = self._bus.subscribe
        self._subscriptions = [
            subscribe(StartSessionRequested, self._on_start_requested),
            subscribe(StopSessionRequested, self._on_stop_requested),
            subscribe(UtteranceCaptured, self._on_utterance),
            subscribe(SpeechStarted, self._on_speech_started, pipeline=PipelineId.INBOUND),
            subscribe(StopPlaybackRequested, self._on_stop_playback),
            subscribe(PrompterReplayRequested, self._on_replay),
            subscribe(PrompterToggleRequested, self._on_prompter_toggle),
            subscribe(PrompterSpeedRequested, self._on_prompter_speed),
            subscribe(AnswerToggleRequested, self._on_answer_toggle),
            subscribe(
                ConversationContextChanged, self._on_context, policy=OverflowPolicy.UNBOUNDED
            ),
        ]

    def detach(self) -> None:
        """Unsubscribe from the bus."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()

    async def start(self) -> None:
        """Start both pipelines and their queues."""
        for pipeline in PipelineId:
            if self._lifecycle.is_active(pipeline):
                continue
            self._lifecycle.transition(pipeline, PipelineState.STARTING)
            self._queues[pipeline] = asyncio.Queue()
            self._workers[pipeline] = asyncio.create_task(
                self._run_queue(pipeline), name=f"pipeline:{pipeline.value}"
            )
            self._lifecycle.transition(pipeline, PipelineState.RUNNING)
        self._bus.publish(SessionStarted())

    async def stop(self) -> None:
        """Stop playback and both pipelines."""
        await self._prompter.cancel(PlaybackStopReason.SHUTDOWN)
        for pipeline in PipelineId:
            if self._lifecycle.is_settled(pipeline):
                continue
            self._lifecycle.transition(pipeline, PipelineState.STOPPING)
            await self._shutdown_queue(pipeline)
            self._lifecycle.transition(pipeline, PipelineState.STOPPED)
        self._bus.publish(SessionStopped())

    async def _shutdown_queue(self, pipeline: PipelineId) -> None:
        worker = self._workers.pop(pipeline, None)
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        self._queues.pop(pipeline, None)

    async def cancel_playback(self, reason: PlaybackStopReason) -> bool:
        """Interrupt the prompter. Returns True when something was playing."""
        return await self._prompter.cancel(reason)

    # -- event handlers ----------------------------------------------------

    async def _on_start_requested(self, event: StartSessionRequested) -> None:
        await self.start()

    async def _on_stop_requested(self, event: StopSessionRequested) -> None:
        await self.stop()

    async def _on_utterance(self, event: UtteranceCaptured) -> None:
        """Queue the utterance so that turns keep their order."""
        pipeline = event.pipeline
        if pipeline is None or not self._lifecycle.is_active(pipeline):
            return
        queue = self._queues.get(pipeline)
        if queue is not None:
            queue.put_nowait(event)

    async def _on_speech_started(self, event: SpeechStarted) -> None:
        """Inbound speech interrupts the prompter, when that is trusted at all.

        Off by default; ``BARGE_IN_ENABLED`` in the settings says why.
        """
        if not self._barge_in_enabled:
            return
        reason = self._prompter.should_interrupt(event.pipeline)
        if reason is None:
            return
        logger.info(
            "Barge-in: remote speech interrupts the prompter",
            extra=log_context(pipeline=event.pipeline, correlation_id=event.correlation_id),
        )
        self._bus.publish(
            StopPlaybackRequested(
                correlation_id=event.correlation_id,
                pipeline=PipelineId.OUTBOUND,
                reason=reason,
            )
        )

    async def _on_stop_playback(self, event: StopPlaybackRequested) -> None:
        await self._prompter.cancel(event.reason)

    async def _on_replay(self, event: PrompterReplayRequested) -> None:
        """Speak the last prompt again."""
        await self._prompter.replay(self._processors[PipelineId.OUTBOUND])

    async def _on_prompter_toggle(self, event: PrompterToggleRequested) -> None:
        await self._prompter.set_enabled(event.enabled, event.correlation_id)

    async def _on_prompter_speed(self, event: PrompterSpeedRequested) -> None:
        self._prompter.set_speed(event.speed, event.correlation_id)

    async def _on_answer_toggle(self, event: AnswerToggleRequested) -> None:
        self._answering.set_enabled(event.enabled)

    async def _on_context(self, event: ConversationContextChanged) -> None:
        self._context = event.window

    # -- queue worker ------------------------------------------------------

    async def _run_queue(self, pipeline: PipelineId) -> None:
        """Process utterances of one pipeline one after another."""
        queue = self._queues[pipeline]
        while True:
            event = await queue.get()
            try:
                await self._process(pipeline, event)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Pipeline %s failed on an utterance",
                    pipeline.value,
                    extra=log_context(pipeline=pipeline, correlation_id=event.correlation_id),
                )
            finally:
                queue.task_done()

    async def _process(self, pipeline: PipelineId, event: UtteranceCaptured) -> None:
        processor = self._processors[pipeline]
        recognized = await processor.recognize(event)
        if recognized is None or not recognized.text.strip():
            self._lifecycle.finish(event.correlation_id, pipeline, succeeded=False)
            return
        cid = event.correlation_id
        translated, answer = await self._understand(pipeline, recognized, cid)
        spoken = translated if pipeline.uses_prompter else english_of(answer)
        if spoken is not None:
            await self._prompt(spoken, correlation_id=cid)
        self._lifecycle.finish(cid, pipeline, succeeded=translated is not None)

    async def _understand(
        self, pipeline: PipelineId, recognized: Recognized, correlation_id: UUID
    ) -> tuple[str | None, SuggestedAnswer | None]:
        """Translate what was said and, for the meeting, suggest a reply.

        Together rather than one after the other: both start from the same
        recognized text and each costs the endpoint two to three seconds, so in
        turn the suggestion would arrive six seconds into a silence the user is
        expected to fill.
        """
        translating = self._processors[pipeline].translate(
            recognized,
            correlation_id=correlation_id,
            pipeline=pipeline,
            context=self._context,
        )
        if pipeline.uses_prompter:
            return await translating, None
        return await asyncio.gather(
            translating,
            self._answering.suggest(
                recognized.text, correlation_id=correlation_id, context=self._context
            ),
        )

    async def _prompt(self, text: str, *, correlation_id: UUID) -> None:
        """Offer the English phrase to the user, in text and possibly in voice."""
        self._prompter.remember(correlation_id, text)
        if self._prompter.enabled and self._degradation.is_usable(ServiceKind.TTS):
            await self._prompter.play(
                self._processors[PipelineId.OUTBOUND], text, correlation_id=correlation_id
            )


__all__ = ["PipelineController"]
