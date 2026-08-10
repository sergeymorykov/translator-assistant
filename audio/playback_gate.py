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

Only playback ending reopens it. Synthesis ending used to as well, as a safety
net for a missed playback event - harmless while the two happened at the same
moment, and the cause of exactly the fault above once playback started being
timed by the sound rather than by the loop: a local voice generates four seconds
of audio in a quarter of a second, so the net opened the gate three and a half
seconds before the prompter stopped talking, and everything it said after that
was recorded as the other participant.
"""

from __future__ import annotations

import logging
import time

from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.base import PipelineId
from core.events.practice import AgentSpeaking
from core.events.prompter import (
    PlaybackCancelled,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
)

logger = logging.getLogger(__name__)

_TAIL_MS = 500.0
"""How long after playback the loopback may still carry our own audio.

The sound card holds a buffer of its own, so the last blocks are still being
played when the clock says the phrase is over. Being deaf for half a second
after the prompter costs nothing that the user notices; being deaf for too
little puts the prompter's own words into the conversation.
"""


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
            subscribe(AgentSpeaking, self._on_agent, policy=OverflowPolicy.UNBOUNDED),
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

    async def _on_agent(self, event: AgentSpeaking) -> None:
        """The rehearsal's interviewer counts as our own audio too."""
        if event.speaking:
            await self._on_started(
                PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="")
            )
            return
        self._close_playback()

    def _close_playback(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._quiet_since = time.perf_counter()
        logger.debug("Prompter finished; inbound stays gated for %.0f ms", self._tail_ms)
