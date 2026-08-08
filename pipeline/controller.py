"""Pipeline controller: the only place that knows what follows what.

The bus delivers events; this controller owns the lifecycle of both pipelines -
start, stop, cancel, replay, barge-in, state transitions and the per pipeline
queues - and applies the barge-in and degradation policies.

One instance serves both pipelines, because barge-in is a decision across them:
inbound speech stops outbound playback.
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.conversation import ConversationContextChanged
from core.events.prompter import PrompterReplayRequested, StopPlaybackRequested
from core.events.system import (
    PipelineStateChanged,
    SessionStarted,
    SessionStopped,
    UtteranceCompleted,
)
from core.events.ui import (
    PrompterSpeedRequested,
    PrompterToggleRequested,
    StartSessionRequested,
    StopSessionRequested,
)
from core.logging_setup import log_context
from core.models.conversation import ConversationWindow
from core.models.enums import PipelineState, PlaybackStopReason
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from pipeline.prompter_session import PrompterSession
from pipeline.state import PipelineStateMachine
from pipeline.utterance import UtteranceProcessor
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
        prompter_enabled: bool = settings.PROMPTER_ENABLED_BY_DEFAULT,
        prompter_speed: float = settings.PROMPTER_SPEED,
    ) -> None:
        self._bus = bus
        self._degradation = DegradationPolicy()
        self._prompter = PrompterSession(bus, enabled=prompter_enabled, speed=prompter_speed)
        self._context = ConversationWindow()
        self._subscriptions: list[Subscription] = []
        self._states = {pid: PipelineStateMachine() for pid in PipelineId}
        self._queues: dict[PipelineId, asyncio.Queue[UtteranceCaptured]] = {}
        self._workers: dict[PipelineId, asyncio.Task[None]] = {}
        self._processors = {
            PipelineId.INBOUND: UtteranceProcessor(
                bus,
                stt=inbound_stt,
                translator=translator,
                tts=None,
                degradation=self._degradation,
            ),
            PipelineId.OUTBOUND: UtteranceProcessor(
                bus,
                stt=outbound_stt,
                translator=translator,
                tts=tts,
                degradation=self._degradation,
            ),
        }

    # -- introspection -----------------------------------------------------

    def state_of(self, pipeline: PipelineId) -> PipelineState:
        """Current lifecycle state of one pipeline."""
        return self._states[pipeline].state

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
            if self._states[pipeline].is_active:
                continue
            self._transition(pipeline, PipelineState.STARTING)
            self._queues[pipeline] = asyncio.Queue()
            self._workers[pipeline] = asyncio.create_task(
                self._run_queue(pipeline), name=f"pipeline:{pipeline.value}"
            )
            self._transition(pipeline, PipelineState.RUNNING)
        self._bus.publish(SessionStarted())

    async def stop(self) -> None:
        """Stop playback and both pipelines."""
        await self._prompter.cancel(PlaybackStopReason.SHUTDOWN)
        for pipeline in PipelineId:
            if self._states[pipeline].state in (PipelineState.IDLE, PipelineState.STOPPED):
                continue
            self._transition(pipeline, PipelineState.STOPPING)
            await self._shutdown_queue(pipeline)
            self._transition(pipeline, PipelineState.STOPPED)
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
        if pipeline is None or not self._states[pipeline].is_active:
            return
        queue = self._queues.get(pipeline)
        if queue is not None:
            queue.put_nowait(event)

    async def _on_speech_started(self, event: SpeechStarted) -> None:
        """Inbound speech interrupts the prompter."""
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
            self._finish(event.correlation_id, pipeline, succeeded=False)
            return
        translated = await processor.translate(
            recognized,
            correlation_id=event.correlation_id,
            pipeline=pipeline,
            context=self._context,
        )
        if translated is not None and pipeline.uses_prompter:
            await self._prompt(translated, correlation_id=event.correlation_id)
        self._finish(event.correlation_id, pipeline, succeeded=translated is not None)

    async def _prompt(self, text: str, *, correlation_id: UUID) -> None:
        """Offer the English phrase to the user, in text and possibly in voice."""
        self._prompter.remember(correlation_id, text)
        if self._prompter.enabled and self._degradation.is_usable(ServiceKind.TTS):
            await self._prompter.play(
                self._processors[PipelineId.OUTBOUND], text, correlation_id=correlation_id
            )

    # -- state -------------------------------------------------------------

    def _finish(self, correlation_id: UUID, pipeline: PipelineId, *, succeeded: bool) -> None:
        self._bus.publish(
            UtteranceCompleted(
                correlation_id=correlation_id, pipeline=pipeline, succeeded=succeeded
            )
        )
        self._sync_state(pipeline)

    def _sync_state(self, pipeline: PipelineId) -> None:
        """Reflect service health in the pipeline state."""
        machine = self._states[pipeline]
        if not machine.is_active:
            return
        target = PipelineState.RUNNING if self._degradation.all_healthy else PipelineState.DEGRADED
        if target is not machine.state:
            self._transition(pipeline, target)

    def _transition(self, pipeline: PipelineId, target: PipelineState) -> None:
        previous = self._states[pipeline].to(target)
        self._bus.publish(
            PipelineStateChanged(
                correlation_id=new_correlation_id(),
                pipeline=pipeline,
                state=target,
                previous_state=previous,
            )
        )


__all__ = ["PipelineController"]
