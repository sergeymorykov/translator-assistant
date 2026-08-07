"""Asynchronous event bus.

The bus only delivers events; it holds no business logic.

Delivery model: every subscriber owns a queue and a worker task, so publishing
never waits for a consumer. This is what keeps audio processing from being
blocked by a slow UI.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum, unique
from types import TracebackType
from typing import Any, TypeVar, cast

from config import settings
from core.events.base import Event, PipelineId
from core.events.system import ErrorOccurred

logger = logging.getLogger(__name__)

E = TypeVar("E", bound=Event)

Handler = Callable[[Event], Awaitable[None]]


@unique
class OverflowPolicy(StrEnum):
    """What happens when a subscriber falls behind."""

    DROP_OLDEST = "drop_oldest"
    """Bounded queue; the oldest event is discarded. For audio, where a stale
    chunk is worse than a missing one."""

    UNBOUNDED = "unbounded"
    """Unbounded queue; nothing is ever lost. For subtitles and the
    conversation log."""


@dataclass(slots=True)
class Subscription:
    """Handle returned by :meth:`EventBus.subscribe`."""

    event_type: type[Event]
    handler: Handler
    pipeline: PipelineId | None
    policy: OverflowPolicy
    queue: asyncio.Queue[Event] = field(repr=False)
    worker: asyncio.Task[None] | None = field(default=None, repr=False)
    dropped: int = 0

    def accepts(self, event: Event) -> bool:
        """Whether this subscription wants the event.

        Global events (``pipeline is None``) reach every subscriber regardless
        of its filter.
        """
        if not isinstance(event, self.event_type):
            return False
        return self.pipeline is None or event.is_global or event.pipeline is self.pipeline


class EventBus:
    """Type routed publish/subscribe bus."""

    def __init__(self, *, default_maxsize: int = settings.EVENT_QUEUE_MAXSIZE) -> None:
        self._default_maxsize = default_maxsize
        self._subscriptions: list[Subscription] = []
        self._routes: dict[tuple[type[Event], PipelineId | None], tuple[Subscription, ...]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._running = False

    # -- lifecycle ---------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True between :meth:`start` and :meth:`stop`."""
        return self._running

    async def start(self) -> None:
        """Bind the bus to the running loop and start subscriber workers."""
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        self._running = True
        for subscription in self._subscriptions:
            self._ensure_worker(subscription)

    async def stop(self) -> None:
        """Stop all workers after the queues have been drained."""
        if not self._running:
            return
        await self.drain()
        self._running = False
        workers = [s.worker for s in self._subscriptions if s.worker is not None]
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        for subscription in self._subscriptions:
            subscription.worker = None
        self._loop = None

    async def drain(self) -> None:
        """Wait until every queued event has been fully handled."""
        while True:
            await asyncio.gather(*(s.queue.join() for s in list(self._subscriptions)))
            await asyncio.sleep(0)
            if all(s.queue.empty() for s in self._subscriptions):
                return

    async def __aenter__(self) -> EventBus:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.stop()

    # -- subscription ------------------------------------------------------

    def subscribe(
        self,
        event_type: type[E],
        handler: Callable[[E], Awaitable[None]],
        *,
        pipeline: PipelineId | None = None,
        policy: OverflowPolicy = OverflowPolicy.DROP_OLDEST,
        maxsize: int | None = None,
    ) -> Subscription:
        """Route events of ``event_type`` and its subclasses to ``handler``.

        ``pipeline`` restricts delivery to one pipeline, which keeps the
        ``if event.pipeline != ...`` check out of every subscriber.
        """
        limit = 0 if policy is OverflowPolicy.UNBOUNDED else (maxsize or self._default_maxsize)
        subscription = Subscription(
            event_type=event_type,
            handler=cast(Handler, handler),
            pipeline=pipeline,
            policy=policy,
            queue=asyncio.Queue(maxsize=limit),
        )
        self._subscriptions.append(subscription)
        self._routes.clear()
        if self._running:
            self._ensure_worker(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        """Remove a subscription and cancel its worker."""
        if subscription not in self._subscriptions:
            return
        self._subscriptions.remove(subscription)
        self._routes.clear()
        if subscription.worker is not None:
            subscription.worker.cancel()
            subscription.worker = None

    # -- publishing --------------------------------------------------------

    def publish(self, event: Event) -> None:
        """Hand the event to every matching subscriber queue and return.

        Never blocks and never awaits a consumer.
        """
        for subscription in self._route(event):
            self._enqueue(subscription, event)

    def publish_threadsafe(self, event: Event) -> None:
        """Publish from a thread that does not run the event loop.

        Needed by audio callbacks, which are invoked outside the loop.
        """
        loop = self._loop
        if loop is None:
            raise RuntimeError("EventBus is not started")
        loop.call_soon_threadsafe(self.publish, event)

    # -- internals ---------------------------------------------------------

    def _route(self, event: Event) -> tuple[Subscription, ...]:
        """Cached routing table.

        The key includes the pipeline because ``accepts`` filters on it; keying
        by type alone would deliver an outbound event to inbound subscribers.
        """
        key = (type(event), event.pipeline)
        cached = self._routes.get(key)
        if cached is None:
            cached = tuple(s for s in self._subscriptions if s.accepts(event))
            self._routes[key] = cached
        return cached

    def _enqueue(self, subscription: Subscription, event: Event) -> None:
        try:
            subscription.queue.put_nowait(event)
        except asyncio.QueueFull:
            self._drop_oldest(subscription)
            subscription.queue.put_nowait(event)

    def _drop_oldest(self, subscription: Subscription) -> None:
        try:
            subscription.queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        subscription.queue.task_done()
        subscription.dropped += 1
        logger.warning(
            "Subscriber %s is behind, dropped %d event(s)",
            _handler_name(subscription.handler),
            subscription.dropped,
        )

    def _ensure_worker(self, subscription: Subscription) -> None:
        if subscription.worker is None or subscription.worker.done():
            subscription.worker = asyncio.create_task(
                self._run_worker(subscription),
                name=f"eventbus:{_handler_name(subscription.handler)}",
            )

    async def _run_worker(self, subscription: Subscription) -> None:
        while True:
            event = await subscription.queue.get()
            try:
                await subscription.handler(event)
            except asyncio.CancelledError:
                subscription.queue.task_done()
                raise
            except Exception as error:
                self._report(subscription, event, error)
                subscription.queue.task_done()
            else:
                subscription.queue.task_done()

    def _report(self, subscription: Subscription, event: Event, error: Exception) -> None:
        """Log and republish a subscriber failure without killing the worker."""
        name = _handler_name(subscription.handler)
        logger.exception(
            "Handler %s failed on %s", name, type(event).__name__, exc_info=error
        )
        if isinstance(event, ErrorOccurred):
            return
        self.publish(
            ErrorOccurred(
                correlation_id=event.correlation_id,
                pipeline=event.pipeline,
                source=name,
                message=f"{type(error).__name__}: {error}",
                recoverable=True,
            )
        )


def _handler_name(handler: Any) -> str:
    """Readable name for logs, for both functions and bound methods."""
    owner = getattr(handler, "__self__", None)
    name = getattr(handler, "__qualname__", repr(handler))
    return f"{type(owner).__name__}.{name}" if owner is not None else str(name)
