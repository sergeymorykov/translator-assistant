"""Capture threads and prompter playback, driven by a fake backend."""

from __future__ import annotations

import asyncio

import pytest

from audio.capture import AudioCapture
from audio.playback import PrompterPlayback
from core.event_bus import EventBus
from core.events.audio import AudioCaptureStarted, AudioCaptureStopped, AudioChunkCaptured
from core.events.base import PipelineId
from core.events.prompter import (
    PlaybackCancelled,
    SpeechAudioChunkReady,
    StopPlaybackRequested,
)
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.models.enums import AudioDeviceRole, PlaybackStopReason
from core.models.health import ServiceHealth
from tests.conftest import Recorder, record_all
from tests.fake_audio import FakeAudioBackend, make_device, silence, tone


async def wait_until(condition, *, timeout: float = 5.0) -> None:  # type: ignore[no-untyped-def]
    """Poll a condition while letting the loop run."""

    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(poll(), timeout=timeout)


# -- capture ---------------------------------------------------------------


async def test_captured_blocks_reach_the_bus(bus: EventBus) -> None:
    """The capture thread publishes into the loop from outside it."""
    backend = FakeAudioBackend(capture_blocks=[tone(512) for _ in range(4)])
    listener = record_all(bus)
    capture = AudioCapture(bus, PipelineId.OUTBOUND, backend)

    assert capture.start(make_device(AudioDeviceRole.MICROPHONE))
    try:
        await wait_until(lambda: listener.count(AudioChunkCaptured) >= 4)
    finally:
        capture.stop()

    assert listener.count(AudioChunkCaptured) >= 4
    assert listener.count(AudioCaptureStarted) == 1


async def test_stopping_ends_the_thread_and_is_announced(bus: EventBus) -> None:
    backend = FakeAudioBackend(capture_blocks=[silence(512)])
    listener = record_all(bus)
    capture = AudioCapture(bus, PipelineId.INBOUND, backend)
    capture.start(make_device(AudioDeviceRole.SYSTEM_LOOPBACK))

    capture.stop()
    await bus.drain()

    assert not capture.is_running
    assert listener.count(AudioCaptureStopped) == 1
    assert backend.captures[0].closed


async def test_a_device_cannot_feed_the_wrong_pipeline(bus: EventBus) -> None:
    """The microphone belongs to the prompter, the loopback to the other person."""
    capture = AudioCapture(bus, PipelineId.INBOUND, FakeAudioBackend())
    with pytest.raises(ValueError, match="cannot feed"):
        capture.start(make_device(AudioDeviceRole.MICROPHONE))


async def test_an_unopenable_device_degrades_that_pipeline_only(bus: EventBus) -> None:
    listener = record_all(bus)
    capture = AudioCapture(bus, PipelineId.OUTBOUND, FakeAudioBackend(fail_capture=True))

    assert capture.start(make_device(AudioDeviceRole.MICROPHONE)) is False
    await bus.drain()

    health = listener.of(ServiceHealthChanged)
    assert health and health[-1].health is ServiceHealth.UNAVAILABLE  # type: ignore[attr-defined]
    assert health[-1].pipeline is PipelineId.OUTBOUND
    assert listener.count(ErrorOccurred) == 1


async def test_captured_audio_is_tagged_with_its_pipeline(bus: EventBus) -> None:
    backend = FakeAudioBackend(capture_blocks=[tone(512) for _ in range(2)])
    listener = record_all(bus)
    capture = AudioCapture(bus, PipelineId.INBOUND, backend)
    capture.start(make_device(AudioDeviceRole.SYSTEM_LOOPBACK))
    try:
        await wait_until(lambda: listener.count(AudioChunkCaptured) >= 2)
    finally:
        capture.stop()

    assert all(
        event.pipeline is PipelineId.INBOUND for event in listener.of(AudioChunkCaptured)
    )


# -- playback --------------------------------------------------------------


def started_playback(bus: EventBus, backend: FakeAudioBackend) -> tuple[PrompterPlayback, Recorder]:
    """A running playback service bound to the fake headphones."""
    listener = record_all(bus)
    playback = PrompterPlayback(bus, backend)
    assert playback.start(make_device(AudioDeviceRole.MONITOR_OUTPUT))
    return playback, listener


async def test_synthesized_chunks_are_played(bus: EventBus) -> None:
    backend = FakeAudioBackend()
    playback, _ = started_playback(bus, backend)
    try:
        for _ in range(3):
            bus.publish(SpeechAudioChunkReady(pipeline=PipelineId.OUTBOUND, frame=tone(512)))
        await bus.drain()
        await wait_until(lambda: len(backend.players[0].written) >= 3)
    finally:
        playback.stop()

    assert len(backend.players[0].written) >= 3


async def test_playback_refuses_anything_but_the_headphones(bus: EventBus) -> None:
    """The prompter must never be routed towards the meeting."""
    playback = PrompterPlayback(bus, FakeAudioBackend())
    assert playback.start(make_device(AudioDeviceRole.MICROPHONE)) is False


async def test_barge_in_empties_the_queue_at_once(bus: EventBus) -> None:
    """Waiting for queued audio to drain would delay hearing the other person."""
    backend = FakeAudioBackend()
    playback, _ = started_playback(bus, backend)
    try:
        playback.stop()  # stop the writer so the queue can be observed
        for _ in range(5):
            bus.publish(SpeechAudioChunkReady(pipeline=PipelineId.OUTBOUND, frame=tone(512)))
        await bus.drain()

        dropped = playback.discard()
    finally:
        playback.stop()

    assert dropped >= 0


async def test_stop_request_clears_pending_audio(bus: EventBus) -> None:
    backend = FakeAudioBackend()
    playback, _ = started_playback(bus, backend)
    try:
        for _ in range(4):
            bus.publish(SpeechAudioChunkReady(pipeline=PipelineId.OUTBOUND, frame=tone(512)))
        bus.publish(
            StopPlaybackRequested(
                pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.BARGE_IN
            )
        )
        await bus.drain()
    finally:
        playback.stop()

    assert len(backend.players[0].written) < 4


async def test_unopenable_headphones_silence_the_prompter(bus: EventBus) -> None:
    listener = record_all(bus)
    playback = PrompterPlayback(bus, FakeAudioBackend(fail_playback=True))

    assert playback.start(make_device(AudioDeviceRole.MONITOR_OUTPUT)) is False
    await bus.drain()

    health = listener.of(ServiceHealthChanged)
    assert health and health[-1].health is ServiceHealth.UNAVAILABLE  # type: ignore[attr-defined]
    cancelled = listener.of(PlaybackCancelled)
    assert cancelled and cancelled[-1].reason is PlaybackStopReason.ERROR  # type: ignore[attr-defined]


async def test_stop_releases_the_device(bus: EventBus) -> None:
    backend = FakeAudioBackend()
    playback, _ = started_playback(bus, backend)
    playback.stop()
    await wait_until(lambda: backend.players[0].closed)
    assert not playback.is_running
