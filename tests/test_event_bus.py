"""EventBus behaviour, including the guarantees the architecture depends on."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from core.event_bus import EventBus, OverflowPolicy
from core.events.base import Event, PipelineId
from core.events.stt import TranscriptFinalized
from core.events.system import ErrorOccurred, SessionStarted
from core.models.enums import Language
from tests.conftest import Recorder


def transcript(pipeline: PipelineId, text: str) -> TranscriptFinalized:
    """Build a transcript event for one pipeline."""
    return TranscriptFinalized(
        pipeline=pipeline,
        text=text,
        language=pipeline.source_language,
        confidence=0.9,
        duration_ms=100.0,
    )


async def test_delivers_by_type(bus: EventBus, recorder: Recorder) -> None:
    bus.subscribe(TranscriptFinalized, recorder)
    bus.publish(transcript(PipelineId.INBOUND, "hello"))
    bus.publish(SessionStarted())
    await bus.drain()
    assert recorder.count(TranscriptFinalized) == 1
    assert recorder.count(SessionStarted) == 0


async def test_subscribing_to_base_type_receives_everything(bus: EventBus) -> None:
    listener = Recorder()
    bus.subscribe(Event, listener, policy=OverflowPolicy.UNBOUNDED)
    bus.publish(transcript(PipelineId.OUTBOUND, "hi"))
    bus.publish(SessionStarted())
    await bus.drain()
    assert len(listener.events) == 2


async def test_pipelines_are_isolated(bus: EventBus) -> None:
    """An inbound event must never reach an outbound subscriber."""
    inbound, outbound = Recorder(), Recorder()
    bus.subscribe(TranscriptFinalized, inbound, pipeline=PipelineId.INBOUND)
    bus.subscribe(TranscriptFinalized, outbound, pipeline=PipelineId.OUTBOUND)
    bus.publish(transcript(PipelineId.INBOUND, "remote"))
    bus.publish(transcript(PipelineId.OUTBOUND, "local"))
    await bus.drain()
    assert [e.text for e in inbound.of(TranscriptFinalized)] == ["remote"]  # type: ignore[attr-defined]
    assert [e.text for e in outbound.of(TranscriptFinalized)] == ["local"]  # type: ignore[attr-defined]


async def test_global_events_reach_filtered_subscribers(bus: EventBus, recorder: Recorder) -> None:
    """Session level events belong to no pipeline and must not be filtered out."""
    bus.subscribe(SessionStarted, recorder, pipeline=PipelineId.INBOUND)
    bus.publish(SessionStarted())
    await bus.drain()
    assert recorder.count(SessionStarted) == 1


async def test_multiple_subscribers_all_receive(bus: EventBus) -> None:
    first, second = Recorder(), Recorder()
    bus.subscribe(TranscriptFinalized, first)
    bus.subscribe(TranscriptFinalized, second)
    bus.publish(transcript(PipelineId.INBOUND, "x"))
    await bus.drain()
    assert first.count(TranscriptFinalized) == second.count(TranscriptFinalized) == 1


async def test_handler_failure_is_isolated(bus: EventBus) -> None:
    """One failing module must not stop the others."""
    survivor = Recorder()
    errors = Recorder()

    async def failing(event: Event) -> None:
        raise RuntimeError("boom")

    bus.subscribe(TranscriptFinalized, failing)
    bus.subscribe(TranscriptFinalized, survivor)
    bus.subscribe(ErrorOccurred, errors, policy=OverflowPolicy.UNBOUNDED)

    bus.publish(transcript(PipelineId.INBOUND, "first"))
    bus.publish(transcript(PipelineId.INBOUND, "second"))
    await bus.drain()

    assert survivor.count(TranscriptFinalized) == 2
    assert errors.count(ErrorOccurred) == 2
    assert "boom" in errors.of(ErrorOccurred)[0].message  # type: ignore[attr-defined]


async def test_failing_error_handler_does_not_loop(bus: EventBus) -> None:
    """A handler that fails on ErrorOccurred must not trigger an event storm."""
    seen = 0

    async def failing(event: Event) -> None:
        nonlocal seen
        seen += 1
        raise RuntimeError("still broken")

    bus.subscribe(ErrorOccurred, failing)
    bus.publish(ErrorOccurred(source="test", message="initial"))
    await bus.drain()
    assert seen == 1


async def test_unsubscribe_stops_delivery(bus: EventBus, recorder: Recorder) -> None:
    subscription = bus.subscribe(TranscriptFinalized, recorder)
    bus.publish(transcript(PipelineId.INBOUND, "before"))
    await bus.drain()
    bus.unsubscribe(subscription)
    bus.publish(transcript(PipelineId.INBOUND, "after"))
    await bus.drain()
    assert recorder.count(TranscriptFinalized) == 1


async def test_drop_oldest_keeps_newest(bus: EventBus) -> None:
    """A lagging audio consumer loses stale events, not fresh ones."""
    seen: list[str] = []

    async def slow(event: Event) -> None:
        assert isinstance(event, TranscriptFinalized)
        seen.append(event.text)

    subscription = bus.subscribe(
        TranscriptFinalized, slow, policy=OverflowPolicy.DROP_OLDEST, maxsize=2
    )
    for index in range(6):
        bus.publish(transcript(PipelineId.INBOUND, str(index)))
    await bus.drain()

    assert seen == ["4", "5"], "the newest events must survive, the stale ones are dropped"
    assert subscription.dropped == 4


async def test_unbounded_policy_loses_nothing(bus: EventBus) -> None:
    seen: list[str] = []

    async def slow(event: Event) -> None:
        assert isinstance(event, TranscriptFinalized)
        await asyncio.sleep(0)
        seen.append(event.text)

    bus.subscribe(TranscriptFinalized, slow, policy=OverflowPolicy.UNBOUNDED)
    for index in range(50):
        bus.publish(transcript(PipelineId.OUTBOUND, str(index)))
    await bus.drain()
    assert seen == [str(index) for index in range(50)]


async def test_publish_threadsafe_from_another_thread(bus: EventBus, recorder: Recorder) -> None:
    """Audio callbacks run outside the loop and must still be able to publish."""
    bus.subscribe(TranscriptFinalized, recorder, policy=OverflowPolicy.UNBOUNDED)
    done = threading.Event()

    def producer() -> None:
        for index in range(20):
            bus.publish_threadsafe(transcript(PipelineId.INBOUND, str(index)))
        done.set()

    thread = threading.Thread(target=producer)
    thread.start()
    while not done.is_set():
        await asyncio.sleep(0.001)
    thread.join()
    await bus.drain()
    assert recorder.count(TranscriptFinalized) == 20


async def test_publish_threadsafe_requires_started_bus() -> None:
    with pytest.raises(RuntimeError):
        EventBus().publish_threadsafe(SessionStarted())


async def test_publishing_never_blocks_the_producer(bus: EventBus) -> None:
    """Audio processing must not be blocked by a slow subscriber."""
    gate = asyncio.Event()

    async def stuck(event: Event) -> None:
        await gate.wait()

    bus.subscribe(TranscriptFinalized, stuck, policy=OverflowPolicy.DROP_OLDEST, maxsize=8)

    started = time.perf_counter()
    for index in range(10_000):
        bus.publish(transcript(PipelineId.INBOUND, str(index)))
    elapsed_ms = (time.perf_counter() - started) * 1000

    gate.set()
    await bus.drain()
    assert elapsed_ms < 2000, f"publishing blocked for {elapsed_ms:.0f} ms"


async def test_stop_drains_pending_events(bus: EventBus, recorder: Recorder) -> None:
    bus.subscribe(TranscriptFinalized, recorder, policy=OverflowPolicy.UNBOUNDED)
    for index in range(10):
        bus.publish(transcript(PipelineId.OUTBOUND, str(index)))
    await bus.stop()
    assert recorder.count(TranscriptFinalized) == 10
    assert not bus.is_running


async def test_context_manager_starts_and_stops() -> None:
    instance = EventBus()
    async with instance as started:
        assert started.is_running
    assert not instance.is_running


async def test_language_of_transcript_matches_pipeline(bus: EventBus) -> None:
    assert PipelineId.INBOUND.source_language is Language.EN
    assert PipelineId.OUTBOUND.source_language is Language.RU
