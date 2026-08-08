"""Streaming the output of a blocking engine into the event loop.

Speech recognition and local speech synthesis are both blocking and CPU or GPU
bound: they have to run in a worker thread, and their results have to reach the
loop one by one rather than all at once, because the pipeline is streaming.

The plumbing is identical for both, so it lives here instead of in each provider.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from services.errors import ProviderError

logger = logging.getLogger(__name__)

Emit = Callable[[Any], None]
"""Hands one item, or a :class:`ProviderError`, to the consuming loop."""

_END = object()
"""Sentinel marking the end of the stream."""


async def stream_from_thread(produce: Callable[[Emit], None], *, name: str) -> AsyncIterator[Any]:
    """Run ``produce`` in a worker thread and yield what it emits, in order.

    ``produce`` reports a failure by emitting a :class:`ProviderError`, which is
    raised here; the pipeline then degrades without ever seeing a vendor
    exception.

    The worker is deliberately not awaited: a consumer may stop early - barge-in
    does exactly that - and awaiting while the generator is being closed raises
    "async generator ignored GeneratorExit". The thread finishes on its own, and
    the callback below makes sure a crash in it is not swallowed.
    """
    queue: asyncio.Queue[Any] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def emit(item: Any) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, item)

    def run() -> None:
        try:
            produce(emit)
        finally:
            emit(_END)

    worker = asyncio.create_task(asyncio.to_thread(run), name=name)
    worker.add_done_callback(_report_failure)
    while True:
        item = await queue.get()
        if item is _END:
            return
        if isinstance(item, ProviderError):
            raise item
        yield item


def _report_failure(task: asyncio.Task[None]) -> None:
    """Log a worker thread that died, instead of losing the exception."""
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error("Worker thread %s failed", task.get_name(), exc_info=error)
