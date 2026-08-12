"""Prompter playback session.

Owns everything about the phrase currently being spoken into the headphones:
the cancellable synthesis task, how much of it was heard, the barge-in state
and the last phrase available for replay.

Split out of the controller to keep both modules within the file length limit;
it has no subscriptions of its own, the controller drives it.
"""

from __future__ import annotations

import asyncio
import logging
import math
from uuid import UUID

from config import settings
from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.prompter import (
    PlaybackCancelled,
    PrompterEnabledChanged,
    PrompterSpeedChanged,
)
from core.logging_setup import log_context
from core.models.enums import PlaybackStopReason
from pipeline.barge_in import BargeInPolicy
from pipeline.karaoke import KaraokeScheduler
from pipeline.playback_clock import PlaybackClock
from pipeline.utterance import UtteranceProcessor

logger = logging.getLogger(__name__)


class PrompterSession:
    """Drives one phrase at a time through synthesis and playback."""

    def __init__(
        self, bus: EventBus, *, enabled: bool, speed: float = settings.PROMPTER_SPEED
    ) -> None:
        self._bus = bus
        self._enabled = enabled
        self._speed = clamp_speed(speed)
        self._barge_in = BargeInPolicy()
        self._karaoke = KaraokeScheduler(bus)
        self._task: asyncio.Task[bool] | None = None
        self._stop_reason = PlaybackStopReason.USER
        self._clock = PlaybackClock()
        self._last_prompt: tuple[UUID, str] | None = None

    # -- state -------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        """Whether the prompter may speak."""
        return self._enabled

    @property
    def is_playing(self) -> bool:
        """Whether a phrase is currently audible."""
        return self._barge_in.is_playing

    @property
    def speed(self) -> float:
        """How fast the prompter speaks; 1.0 is the voice's own tempo."""
        return self._speed

    @property
    def last_prompt(self) -> tuple[UUID, str] | None:
        """The phrase that replay would speak again."""
        return self._last_prompt

    def remember(self, correlation_id: UUID, text: str) -> None:
        """Keep the phrase so the user can ask to hear it again."""
        self._last_prompt = (correlation_id, text)

    def should_interrupt(self, pipeline: PipelineId | None) -> PlaybackStopReason | None:
        """Barge-in decision for incoming speech."""
        return self._barge_in.on_speech_started(pipeline)

    # -- playback ----------------------------------------------------------

    async def play(
        self, processor: UtteranceProcessor, text: str, *, correlation_id: UUID
    ) -> None:
        """Speak the phrase, cancellable at any moment.

        Whatever was in the headphones stops first. Turns of the meeting are
        serialized by the pipeline queue and never overlap on their own, but a
        text the user asked to hear does not come from that queue - two voices
        streaming into the same device at once would be neither.
        """
        await self.cancel(PlaybackStopReason.USER)
        self._stop_reason = PlaybackStopReason.USER
        self._barge_in.playback_started()
        self._karaoke.begin(correlation_id)
        # The clock starts on the first block of audio, which is both when the
        # sound begins and what every word offset is measured from.
        self._clock = PlaybackClock(on_start=self._karaoke.playback_started)
        task = asyncio.create_task(
            processor.speak(
                text,
                correlation_id=correlation_id,
                pipeline=PipelineId.OUTBOUND,
                clock=self._clock,
                on_mark=self._karaoke.take,
                speed=self._speed,
            ),
            name="prompter:speak",
        )
        self._task = task
        try:
            spoken = await task
        except asyncio.CancelledError:
            self._publish_cancelled(correlation_id)
            _reraise_if_this_task_is_the_target()
        else:
            if not spoken:
                self.disable(correlation_id, reason="speech synthesis unavailable")
        finally:
            self._barge_in.playback_ended()
            self._task = None

    async def replay(self, processor: UtteranceProcessor) -> None:
        """Speak the last phrase again, at whatever tempo is set now.

        Silently does nothing when there is no phrase or the voice is off: the
        button stays pressable, and a user pressing it early gets silence rather
        than an error.
        """
        last = self._last_prompt
        if last is None or not self._enabled:
            return
        await self.cancel(PlaybackStopReason.USER)
        correlation_id, text = last
        await self.play(processor, text, correlation_id=correlation_id)

    async def cancel(self, reason: PlaybackStopReason) -> bool:
        """Interrupt the current phrase. True when something was playing."""
        self._karaoke.cancel()
        task = self._task
        if task is None or task.done():
            return False
        self._stop_reason = reason
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    # -- enabling ----------------------------------------------------------

    async def set_enabled(self, enabled: bool, correlation_id: UUID) -> None:
        """Switch the voice on or off; the English text stays either way."""
        self._enabled = enabled
        if not enabled:
            await self.cancel(PlaybackStopReason.USER)
        self._bus.publish(
            PrompterEnabledChanged(
                correlation_id=correlation_id,
                pipeline=PipelineId.OUTBOUND,
                enabled=enabled,
                reason="user",
            )
        )

    def set_speed(self, speed: float, correlation_id: UUID) -> None:
        """Change the tempo, from the next phrase on.

        The phrase currently in the headphones is deliberately left alone:
        interrupting it would cost the user what they are already listening to,
        and the replay button is right there to hear it again at the new tempo.
        """
        self._speed = clamp_speed(speed)
        self._bus.publish(
            PrompterSpeedChanged(
                correlation_id=correlation_id,
                pipeline=PipelineId.OUTBOUND,
                speed=self._speed,
            )
        )

    def disable(self, correlation_id: UUID, *, reason: str) -> None:
        """Silence the prompter without losing the text on screen."""
        self._enabled = False
        logger.warning(
            "Prompter disabled: %s",
            reason,
            extra=log_context(pipeline=PipelineId.OUTBOUND, correlation_id=correlation_id),
        )
        self._bus.publish(
            PrompterEnabledChanged(
                correlation_id=correlation_id,
                pipeline=PipelineId.OUTBOUND,
                enabled=False,
                reason=reason,
            )
        )

    # -- internals ---------------------------------------------------------

    def _publish_cancelled(self, correlation_id: UUID) -> None:
        """Report what the user heard, not what the voice managed to generate."""
        self._bus.publish(
            PlaybackCancelled(
                correlation_id=correlation_id,
                pipeline=PipelineId.OUTBOUND,
                reason=self._stop_reason,
                played_ms=self._clock.heard_ms,
            )
        )


def clamp_speed(speed: float) -> float:
    """Keep the tempo inside the range a voice stays intelligible in.

    A value that is not a number at all falls back to the default rather than
    poisoning every later comparison, which is what NaN would do.
    """
    if not math.isfinite(speed):
        return settings.PROMPTER_SPEED
    return min(max(speed, settings.PROMPTER_MIN_SPEED), settings.PROMPTER_MAX_SPEED)


def _reraise_if_this_task_is_the_target() -> None:
    """Tell an interrupted phrase apart from a shutdown of the calling task.

    Stopping playback is expected and must be swallowed, but swallowing a
    cancellation aimed at the queue worker would leave it running forever.
    """
    current = asyncio.current_task()
    if current is not None and current.cancelling() > 0:
        raise asyncio.CancelledError
