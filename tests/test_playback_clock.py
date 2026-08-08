"""The clock that tells generated audio apart from heard audio."""

from __future__ import annotations

import asyncio
import time

import pytest

from pipeline.playback_clock import PlaybackClock


async def test_a_fresh_clock_has_heard_nothing() -> None:
    clock = PlaybackClock()
    assert not clock.has_started
    assert clock.heard_ms == pytest.approx(0.0)
    assert clock.produced_ms == pytest.approx(0.0)


async def test_generated_audio_is_not_heard_audio() -> None:
    """The whole point: a voice faster than realtime runs ahead of the sound."""
    clock = PlaybackClock()
    for _ in range(50):
        clock.add(40.0)

    assert clock.produced_ms == pytest.approx(2000.0)
    assert clock.heard_ms < 100.0


async def test_what_was_heard_grows_with_real_time() -> None:
    clock = PlaybackClock()
    clock.add(1000.0)

    await asyncio.sleep(0.05)

    assert clock.heard_ms == pytest.approx(50.0, abs=25.0)


async def test_nothing_is_heard_beyond_what_exists() -> None:
    """A phrase cannot have been heard past its own end."""
    clock = PlaybackClock()
    clock.add(20.0)

    await asyncio.sleep(0.1)

    assert clock.heard_ms == pytest.approx(20.0)
    assert clock.remaining_ms == pytest.approx(0.0)


async def test_waiting_it_out_takes_as_long_as_the_audio() -> None:
    clock = PlaybackClock()
    clock.add(120.0)

    started = time.perf_counter()
    await clock.wait_out()
    elapsed_ms = (time.perf_counter() - started) * 1000

    assert elapsed_ms == pytest.approx(120.0, abs=60.0)
    assert clock.heard_ms == pytest.approx(clock.produced_ms, abs=1.0)


async def test_waiting_out_audio_already_heard_returns_at_once() -> None:
    clock = PlaybackClock()
    clock.add(10.0)
    await asyncio.sleep(0.05)

    started = time.perf_counter()
    await clock.wait_out()

    assert (time.perf_counter() - started) * 1000 < 20.0


async def test_the_first_block_announces_the_start() -> None:
    """The sound beginning is what word offsets are measured from."""
    starts: list[float] = []
    clock = PlaybackClock(on_start=lambda: starts.append(time.perf_counter()))

    clock.add(20.0)
    clock.add(20.0)

    assert len(starts) == 1, "the start is a single moment, not every block"
    assert clock.has_started


async def test_waiting_can_be_interrupted() -> None:
    """Cancelling the waiter is how barge-in cuts a phrase short."""
    clock = PlaybackClock()
    clock.add(5000.0)
    task = asyncio.create_task(clock.wait_out())
    await asyncio.sleep(0.02)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert clock.heard_ms < 200.0, "only what was heard counts"
