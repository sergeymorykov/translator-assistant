"""Turns a stream of audio blocks into utterances.

Sits between capture and recognition: it decides where one utterance ends, and
publishes the events the pipeline controller already reacts to.

Two rules make the result usable: a short silence does not end an utterance,
because people pause inside sentences; and a few blocks recorded before speech
was detected are kept, because the detector always notices slightly late.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from uuid import UUID

from audio.conversion import concat
from audio.playback_gate import PlaybackGate
from audio.vad import VoiceActivityDetector
from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import AudioChunkCaptured, SpeechEnded, SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.logging_setup import log_context
from core.models.audio import AudioFrame

logger = logging.getLogger(__name__)

_PRE_ROLL_BLOCKS = 6
"""Blocks kept before speech is detected, so the first syllable is not lost."""


@dataclass
class _Segment:
    """Audio collected for one utterance of one pipeline."""

    correlation_id: UUID
    frames: list[AudioFrame] = field(default_factory=list)
    silent_ms: float = 0.0

    @property
    def duration_ms(self) -> float:
        """How much audio has been collected."""
        return sum(frame.duration_ms for frame in self.frames)


class UtteranceSegmenter:
    """Groups captured blocks into utterances for one pipeline."""

    def __init__(
        self,
        bus: EventBus,
        pipeline: PipelineId,
        detector: VoiceActivityDetector,
        *,
        gate: PlaybackGate | None = None,
        silence_to_end_ms: float = settings.VAD_SILENCE_TO_END_MS,
        min_utterance_ms: float = settings.VAD_MIN_UTTERANCE_MS,
        max_utterance_ms: float = settings.VAD_MAX_UTTERANCE_MS,
    ) -> None:
        self._bus = bus
        self._pipeline = pipeline
        self._detector = detector
        self._gate = gate
        self._silence_to_end_ms = silence_to_end_ms
        self._min_utterance_ms = min_utterance_ms
        self._max_utterance_ms = max_utterance_ms
        self._segment: _Segment | None = None
        self._pre_roll: deque[AudioFrame] = deque(maxlen=_PRE_ROLL_BLOCKS)
        self._subscription: Subscription | None = None

    @property
    def is_speaking(self) -> bool:
        """Whether an utterance is currently being collected."""
        return self._segment is not None

    def start(self) -> None:
        """Subscribe to captured audio of this pipeline."""
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                AudioChunkCaptured,
                self._on_chunk,
                pipeline=self._pipeline,
                policy=OverflowPolicy.DROP_OLDEST,
            )

    def stop(self) -> None:
        """Unsubscribe and drop any half collected utterance."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None
        self._segment = None
        self._pre_roll.clear()
        self._detector.reset()

    async def _on_chunk(self, event: AudioChunkCaptured) -> None:
        frame = event.frame
        if self._gate is not None and self._gate.is_echoing:
            self._on_echo(frame)
            return
        if self._detector.is_speech(frame):
            self._on_voiced(frame)
        else:
            self._on_silence(frame)

    def _on_echo(self, frame: AudioFrame) -> None:
        """Our own prompter is coming back through the loopback: ignore it.

        The block is treated as silence rather than dropped, so an utterance
        that was already in progress still ends properly.
        """
        if self._segment is not None:
            self._on_silence(frame)
        else:
            self._pre_roll.clear()

    def _on_voiced(self, frame: AudioFrame) -> None:
        if self._segment is None:
            self._begin(frame)
            return
        self._segment.frames.append(frame)
        self._segment.silent_ms = 0.0
        if self._segment.duration_ms >= self._max_utterance_ms:
            logger.info(
                "Utterance reached the length limit, cutting it here",
                extra=self._context(self._segment.correlation_id),
            )
            self._finish()

    def _on_silence(self, frame: AudioFrame) -> None:
        if self._segment is None:
            self._pre_roll.append(frame)
            return
        self._segment.frames.append(frame)
        self._segment.silent_ms += frame.duration_ms
        if self._segment.silent_ms >= self._silence_to_end_ms:
            self._finish()

    def _begin(self, frame: AudioFrame) -> None:
        """Speech started: open a segment, keeping the blocks just before it."""
        segment = _Segment(correlation_id=new_correlation_id())
        segment.frames.extend(self._pre_roll)
        segment.frames.append(frame)
        self._pre_roll.clear()
        self._segment = segment
        logger.debug("Speech started", extra=self._context(segment.correlation_id))
        self._bus.publish(
            SpeechStarted(correlation_id=segment.correlation_id, pipeline=self._pipeline)
        )

    def _finish(self) -> None:
        """Speech ended: publish the utterance unless it was too short to matter."""
        segment = self._segment
        if segment is None:
            return
        self._segment = None
        self._bus.publish(
            SpeechEnded(
                correlation_id=segment.correlation_id,
                pipeline=self._pipeline,
                # Dated back to the last voiced block: the speaker stopped then,
                # and the silence we waited through is part of their wait, not
                # of the recording. Latency is measured from this instant.
                created_at=time.perf_counter() - segment.silent_ms / 1000.0,
                duration_ms=segment.duration_ms,
            )
        )
        speech_ms = segment.duration_ms - segment.silent_ms
        if speech_ms < self._min_utterance_ms:
            logger.debug(
                "Ignoring a %.0f ms noise burst",
                speech_ms,
                extra=self._context(segment.correlation_id),
            )
            return
        self._bus.publish(
            UtteranceCaptured(
                correlation_id=segment.correlation_id,
                pipeline=self._pipeline,
                frame=concat(segment.frames),
            )
        )

    def _context(self, correlation_id: UUID) -> dict[str, str]:
        return log_context(pipeline=self._pipeline, correlation_id=correlation_id)
