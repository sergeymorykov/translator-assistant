"""Segmentation of a block stream into utterances."""

from __future__ import annotations

import pytest

from audio.segmenter import UtteranceSegmenter
from core.event_bus import EventBus
from core.events.audio import AudioChunkCaptured, SpeechEnded, SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId
from core.models.audio import AudioFrame
from tests.conftest import Recorder, record_all
from tests.fake_audio import RATE, silence, tone

BLOCK = 512
BLOCK_MS = BLOCK * 1000 / RATE


class ScriptedDetector:
    """Reports speech for the blocks a test says are speech."""

    def __init__(self, pattern: str) -> None:
        self._pattern = pattern
        self.index = 0
        self.resets = 0

    def is_speech(self, frame: AudioFrame) -> bool:
        position = min(self.index, len(self._pattern) - 1)
        self.index += 1
        return self._pattern[position] == "S"

    def reset(self) -> None:
        self.resets += 1
        self.index = 0


async def feed(bus: EventBus, blocks: int, *, pipeline: PipelineId = PipelineId.OUTBOUND) -> None:
    """Publish captured blocks; content does not matter, the detector is scripted."""
    for index in range(blocks):
        frame = tone(BLOCK) if index % 2 else silence(BLOCK)
        bus.publish(AudioChunkCaptured(pipeline=pipeline, frame=frame))
    await bus.drain()


def build(
    bus: EventBus,
    pattern: str,
    *,
    silence_to_end_ms: float = 700.0,
    min_utterance_ms: float = 300.0,
    max_utterance_ms: float = 15000.0,
) -> tuple[UtteranceSegmenter, Recorder]:
    """A started segmenter driven by a scripted detector."""
    listener = record_all(bus)
    segmenter = UtteranceSegmenter(
        bus,
        PipelineId.OUTBOUND,
        ScriptedDetector(pattern),
        silence_to_end_ms=silence_to_end_ms,
        min_utterance_ms=min_utterance_ms,
        max_utterance_ms=max_utterance_ms,
    )
    segmenter.start()
    return segmenter, listener


async def test_speech_start_is_announced(bus: EventBus) -> None:
    _, listener = build(bus, "..SSSS")
    await feed(bus, 6)
    assert listener.count(SpeechStarted) == 1


async def test_silence_alone_produces_nothing(bus: EventBus) -> None:
    _, listener = build(bus, "......")
    await feed(bus, 6)
    assert listener.count(SpeechStarted) == 0
    assert listener.count(UtteranceCaptured) == 0


async def test_an_utterance_is_published_after_the_pause(bus: EventBus) -> None:
    _, listener = build(bus, "SSSSSSSSSS" + "." * 40, silence_to_end_ms=200.0)
    await feed(bus, 50)

    assert listener.count(SpeechEnded) == 1
    assert listener.count(UtteranceCaptured) == 1


async def test_a_short_pause_does_not_split_an_utterance(bus: EventBus) -> None:
    """People pause inside sentences; that must not become two utterances."""
    _, listener = build(
        bus, "SSSS.SSSS" + "." * 40, silence_to_end_ms=300.0, min_utterance_ms=100.0
    )
    await feed(bus, 60)

    assert listener.count(SpeechStarted) == 1
    assert listener.count(UtteranceCaptured) == 1


async def test_the_utterance_includes_audio_from_before_detection(bus: EventBus) -> None:
    """Detection is always slightly late, so the first syllable must be kept."""
    _, listener = build(
        bus, "..." + "S" * 12 + "." * 40, silence_to_end_ms=200.0, min_utterance_ms=100.0
    )
    await feed(bus, 60)

    captured = listener.of(UtteranceCaptured)[0]
    speech_ms = 12 * BLOCK_MS
    assert captured.frame.duration_ms > speech_ms  # type: ignore[attr-defined]


async def test_a_brief_noise_burst_is_ignored(bus: EventBus) -> None:
    """A door slam should not be sent to recognition."""
    _, listener = build(
        bus, "S" + "." * 40, silence_to_end_ms=200.0, min_utterance_ms=500.0
    )
    await feed(bus, 45)

    assert listener.count(SpeechEnded) == 1
    assert listener.count(UtteranceCaptured) == 0, "too short to be worth transcribing"


async def test_a_very_long_utterance_is_cut(bus: EventBus) -> None:
    """Recognition must not wait forever for someone who never stops."""
    _, listener = build(bus, "S" * 200, max_utterance_ms=400.0)
    await feed(bus, 60)

    assert listener.count(UtteranceCaptured) >= 1
    first = listener.of(UtteranceCaptured)[0]
    assert first.frame.duration_ms <= 600.0  # type: ignore[attr-defined]


async def test_each_utterance_gets_its_own_correlation_id(bus: EventBus) -> None:
    _, listener = build(bus, "SSSS" + "." * 20 + "SSSS" + "." * 20, silence_to_end_ms=200.0)
    await feed(bus, 48)

    ids = {event.correlation_id for event in listener.of(UtteranceCaptured)}
    assert len(ids) == listener.count(UtteranceCaptured)


async def test_the_segmenter_only_hears_its_own_pipeline(bus: EventBus) -> None:
    _, listener = build(bus, "S" * 12 + "." * 40, silence_to_end_ms=200.0)
    await feed(bus, 50, pipeline=PipelineId.INBOUND)

    assert listener.count(SpeechStarted) == 0


async def test_stop_forgets_a_half_collected_utterance(bus: EventBus) -> None:
    segmenter, listener = build(bus, "SSSS")
    await feed(bus, 4)
    collecting = segmenter.is_speaking

    segmenter.stop()
    after_stop = segmenter.is_speaking

    assert (collecting, after_stop) == (True, False)
    assert listener.count(UtteranceCaptured) == 0


async def test_speech_end_is_dated_to_when_talking_stopped(bus: EventBus) -> None:
    """Latency is measured from this instant, so the waited-out pause must not
    be counted as processing time."""
    _, listener = build(
        bus, "S" * 12 + "." * 40, silence_to_end_ms=200.0, min_utterance_ms=100.0
    )
    await feed(bus, 60)

    ended = listener.of(SpeechEnded)[0]
    captured = listener.of(UtteranceCaptured)[0]
    assert ended.created_at < captured.created_at, "the speaker stopped before we noticed"


async def test_published_frames_are_playable_audio(bus: EventBus) -> None:
    """The utterance must be one continuous frame, not a list of blocks."""
    _, listener = build(
        bus, "S" * 12 + "." * 40, silence_to_end_ms=200.0, min_utterance_ms=100.0
    )
    await feed(bus, 60)

    frame = listener.of(UtteranceCaptured)[0].frame  # type: ignore[attr-defined]
    assert frame.sample_rate == RATE
    assert frame.channels == 1
    assert frame.duration_ms == pytest.approx(frame.frame_count * 1000 / RATE)
