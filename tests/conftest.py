"""Shared fixtures."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest

from core.event_bus import EventBus, OverflowPolicy
from core.events.base import Event
from core.models.audio import AudioFrame, SampleFormat

if TYPE_CHECKING:
    from tests.harness import Harness


@pytest.fixture
async def bus() -> AsyncIterator[EventBus]:
    """A started bus that is stopped after the test."""
    instance = EventBus()
    await instance.start()
    try:
        yield instance
    finally:
        await instance.stop()


class Recorder:
    """Collects every event it receives, in order."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)

    def of(self, event_type: type[Event]) -> list[Event]:
        """Received events of one exact type."""
        return [event for event in self.events if isinstance(event, event_type)]

    def count(self, event_type: type[Event]) -> int:
        """How many events of one type arrived."""
        return len(self.of(event_type))


@pytest.fixture
def recorder() -> Recorder:
    """A reusable recording handler."""
    return Recorder()


def record_all(bus: EventBus) -> Recorder:
    """Subscribe a recorder to every event on the bus."""
    listener = Recorder()
    bus.subscribe(Event, listener, policy=OverflowPolicy.UNBOUNDED)
    return listener


def make_frame(*, duration_ms: float = 1000.0, sample_rate: int = 16000) -> AudioFrame:
    """Silent mono frame of the requested duration."""
    frames = int(sample_rate * duration_ms / 1000)
    return AudioFrame(
        samples=b"\x00\x00" * frames,
        sample_rate=sample_rate,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )


@pytest.fixture
async def harness(bus: EventBus) -> AsyncIterator[Harness]:
    """A started controller with mock providers and conversation memory."""
    from tests.harness import build_harness

    instance = await build_harness(bus)
    try:
        yield instance
    finally:
        await instance.shutdown()
