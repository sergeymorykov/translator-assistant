"""Scripted utterance input.

Turns a typed phrase into the same events a microphone would produce, so both
pipelines can be exercised before audio capture exists and reproduced later
without a live meeting.

Only usable with providers that accept a script; the real Whisper provider will
ignore this service entirely.
"""

from __future__ import annotations

import logging

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import SpeechEnded, SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.ui import SimulatedUtteranceRequested
from core.logging_setup import log_context
from core.models.audio import AudioFrame, SampleFormat
from services.stt.mock_provider import MockSpeechToTextProvider

logger = logging.getLogger(__name__)

_MS_PER_CHARACTER = 55.0
_MIN_DURATION_MS = 300.0


class ScriptedInput:
    """Feeds typed phrases into the pipelines as if they had been spoken."""

    def __init__(
        self,
        bus: EventBus,
        *,
        inbound_stt: MockSpeechToTextProvider,
        outbound_stt: MockSpeechToTextProvider,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
    ) -> None:
        self._bus = bus
        self._providers = {
            PipelineId.INBOUND: inbound_stt,
            PipelineId.OUTBOUND: outbound_stt,
        }
        self._sample_rate = sample_rate
        self._subscription: Subscription | None = None

    def start(self) -> None:
        """Listen for simulated utterances."""
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                SimulatedUtteranceRequested, self._on_requested, policy=OverflowPolicy.UNBOUNDED
            )

    def stop(self) -> None:
        """Stop listening."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None

    async def _on_requested(self, event: SimulatedUtteranceRequested) -> None:
        pipeline = event.pipeline
        text = event.text.strip()
        if pipeline is None or not text:
            return
        self._providers[pipeline].push(text)
        self._publish_utterance(text, pipeline)

    def _publish_utterance(self, text: str, pipeline: PipelineId) -> None:
        """Emit the same sequence a capture device and VAD would emit."""
        correlation_id = new_correlation_id()
        frame = self._silence(text)
        logger.info(
            "Simulated utterance on %s: %s",
            pipeline.value,
            text,
            extra=log_context(pipeline=pipeline, correlation_id=correlation_id),
        )
        self._bus.publish(SpeechStarted(correlation_id=correlation_id, pipeline=pipeline))
        self._bus.publish(
            SpeechEnded(
                correlation_id=correlation_id, pipeline=pipeline, duration_ms=frame.duration_ms
            )
        )
        self._bus.publish(
            UtteranceCaptured(correlation_id=correlation_id, pipeline=pipeline, frame=frame)
        )

    def _silence(self, text: str) -> AudioFrame:
        """A frame whose length matches how long the phrase would take to say."""
        duration_ms = max(_MIN_DURATION_MS, len(text) * _MS_PER_CHARACTER)
        frames = int(self._sample_rate * duration_ms / 1000)
        return AudioFrame(
            samples=b"\x00\x00" * frames,
            sample_rate=self._sample_rate,
            channels=1,
            sample_format=SampleFormat.INT16,
            timestamp=0.0,
        )
