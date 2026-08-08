"""How much of a phrase has actually reached the ear.

Synthesis is not playback. The local voice produces four seconds of audio in a
quarter of a second, so counting the blocks a provider handed over says how much
was generated, not how much was heard.

Everything that has to know whether the prompter is still speaking reads this
clock: barge-in, so remote speech interrupts a phrase that is still audible; the
report of an interrupted phrase, so it states what the user got to hear; and the
end of playback, which is a moment in real time rather than the end of a loop.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable


class PlaybackClock:
    """Real time elapsed against the audio produced for one phrase."""

    __slots__ = ("_on_start", "_produced_ms", "_started_at")

    def __init__(self, on_start: Callable[[], None] | None = None) -> None:
        self._on_start = on_start
        self._started_at: float | None = None
        self._produced_ms = 0.0

    @property
    def has_started(self) -> bool:
        """Whether the first block of audio has been handed over."""
        return self._started_at is not None

    @property
    def produced_ms(self) -> float:
        """Audio generated so far, heard or not."""
        return self._produced_ms

    @property
    def heard_ms(self) -> float:
        """Audio the user has had time to hear.

        Never more than exists: a phrase cannot have been heard past its end.
        """
        if self._started_at is None:
            return 0.0
        elapsed_ms = (time.perf_counter() - self._started_at) * 1000.0
        return min(elapsed_ms, self._produced_ms)

    @property
    def remaining_ms(self) -> float:
        """Audio already generated but not yet heard."""
        return self._produced_ms - self.heard_ms

    def add(self, chunk_ms: float) -> None:
        """Record one block. The first one starts the clock."""
        if self._started_at is None:
            self._started_at = time.perf_counter()
            if self._on_start is not None:
                self._on_start()
        self._produced_ms += chunk_ms

    async def wait_out(self) -> None:
        """Sleep until everything generated so far has been heard.

        Cancelling the waiter is how a phrase is interrupted, so this is the
        point where barge-in takes effect once synthesis has run ahead.
        """
        remaining_ms = self.remaining_ms
        if remaining_ms > 0:
            await asyncio.sleep(remaining_ms / 1000.0)
