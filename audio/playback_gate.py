"""Protection against the prompter hearing itself.

Loopback capture takes the whole mix of an output device, and the prompter
plays into that same device - the user listens to the meeting and to the
pronunciation hint through one pair of headphones. So every synthesized phrase
comes straight back into the inbound pipeline.

Left alone that produces two visible faults: the prompter interrupts itself
through barge-in, and its own words are recorded as something the other person
said, poisoning the conversation log and the translation context.

The gate closes the inbound pipeline while the prompter is audible, plus a
short tail because loopback lags behind playback.
"""

from __future__ import annotations

import logging
import time

from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.prompter import (
    PlaybackCancelled,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechSynthesisCompleted,
)

logger = logging.getLogger(__name__)

_TAIL_MS = 250.0
"""How long after playback the loopback may still carry our own audio."""


class PlaybackGate:
    """Tracks whether our own audio is currently going out of the speakers."""

    def __init__(self, bus: EventBus, *, tail_ms: float = _TAIL_MS) -> None:
        self._bus = bus
        self._tail_ms = tail_ms
        self._playing = False
        self._quiet_since: float | None = None
        self._subscriptions: list[Subscription] = []

    @property
    def is_open(self) -> bool:
        """True when incoming audio can be trusted to come from the meeting."""
        return not self.is_echoing

    @property
    def is_echoing(self) -> bool:
        """True while the prompter is audible or its tail may still be heard."""
        if self._playing:
            return True
        if self._quiet_since is None:
            return False
        elapsed_ms = (time.perf_counter() - self._quiet_since) * 1000.0
        if elapsed_ms >= self._tail_ms:
            self._quiet_since = None
            return False
        return True

    def start(self) -> None:
        """Follow prompter playback on the bus."""
        if self._subscriptions:
            return
        subscribe = self._bus.subscribe
        self._subscriptions = [
            subscribe(PrompterPlaybackStarted, self._on_started, policy=OverflowPolicy.UNBOUNDED),
            subscribe(PrompterPlaybackFinished, self._on_stopped, policy=OverflowPolicy.UNBOUNDED),
            subscribe(PlaybackCancelled, self._on_stopped, policy=OverflowPolicy.UNBOUNDED),
            subscribe(
                SpeechSynthesisCompleted, self._on_synthesis_done, policy=OverflowPolicy.UNBOUNDED
            ),
        ]

    def stop(self) -> None:
        """Stop following playback and reopen the gate."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()
        self._playing = False
        self._quiet_since = None

    async def _on_started(self, event: PrompterPlaybackStarted) -> None:
        self._playing = True
        self._quiet_since = None

    async def _on_stopped(self, event: PrompterPlaybackFinished | PlaybackCancelled) -> None:
        self._close_playback()

    async def _on_synthesis_done(self, event: SpeechSynthesisCompleted) -> None:
        """Synthesis ending is a safety net if a playback event is ever missed."""
        if self._playing:
            self._close_playback()

    def _close_playback(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._quiet_since = time.perf_counter()
        logger.debug("Prompter finished; inbound stays gated for %.0f ms", self._tail_ms)
