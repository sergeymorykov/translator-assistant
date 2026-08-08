"""Highlighting the word the prompter is speaking right now.

Synthesis runs far ahead of the sound: the local voice produces four seconds of
audio in a quarter of a second, so the word timings are all known long before
the words are heard. They therefore cannot be announced as they are produced -
they have to be held and released against a clock that starts when the first
block reaches the headphones.

The scheduler deliberately outlives the synthesis task that fed it. Synthesis
finishing is not the phrase ending; only a barge-in, a stop or the next phrase
ends it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from uuid import UUID

from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.prompter import PrompterWordSpoken
from core.models.speech import WordMark

logger = logging.getLogger(__name__)


class KaraokeScheduler:
    """Releases word marks in time with the audio they describe."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._task: asyncio.Task[None] | None = None
        self._pending: list[WordMark] = []
        self._started_at: float | None = None
        self._correlation_id: UUID | None = None

    @property
    def is_running(self) -> bool:
        """Whether words are still waiting to be announced."""
        return self._task is not None and not self._task.done()

    def begin(self, correlation_id: UUID) -> None:
        """Start a new phrase, dropping anything left of the previous one."""
        self.cancel()
        self._pending = []
        self._started_at = None
        self._correlation_id = correlation_id

    def take(self, mark: WordMark) -> None:
        """Accept one word from the voice, whenever the voice knows about it."""
        self._pending.append(mark)
        self._wake()

    def playback_started(self) -> None:
        """Anchor the clock: this is the moment word offsets count from."""
        if self._started_at is None:
            self._started_at = time.perf_counter()
        self._wake()

    def cancel(self) -> None:
        """Stop highlighting. The text stays on screen, unhighlighted."""
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()

    # -- internals ---------------------------------------------------------

    def _wake(self) -> None:
        """Run the releasing loop once there is both a clock and a word."""
        if self._started_at is None or not self._pending or self.is_running:
            return
        self._task = asyncio.create_task(self._run(), name="prompter:karaoke")
        self._task.add_done_callback(_report_failure)

    async def _run(self) -> None:
        """Announce each word when its moment arrives, in order."""
        while self._pending:
            mark = self._pending.pop(0)
            await self._wait_for(mark)
            self._publish(mark)

    async def _wait_for(self, mark: WordMark) -> None:
        """Sleep until the word is being heard, or not at all if it already is.

        A word whose moment has passed is announced immediately rather than
        skipped: the highlight then catches up within a word instead of leaving
        the reader with nothing to follow.
        """
        assert self._started_at is not None
        remaining = mark.offset_ms / 1000 - (time.perf_counter() - self._started_at)
        if remaining > 0:
            await asyncio.sleep(remaining)

    def _publish(self, mark: WordMark) -> None:
        assert self._correlation_id is not None
        self._bus.publish(
            PrompterWordSpoken(
                correlation_id=self._correlation_id,
                pipeline=PipelineId.OUTBOUND,
                word=mark,
            )
        )


def _report_failure(task: asyncio.Task[None]) -> None:
    """Losing the highlight must not be silent, and must not stop the prompter."""
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.warning("Word highlighting stopped", exc_info=error)
