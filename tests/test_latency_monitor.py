"""Latency monitor: the two second budget must be measurable, not assumed."""

from __future__ import annotations

import time
from uuid import UUID

import pytest

from core.event_bus import EventBus
from core.events.audio import SpeechEnded, SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.prompter import PrompterPlaybackStarted
from core.events.stt import TranscriptFinalized, TranscriptionStarted
from core.events.system import (
    LatencyBudgetExceeded,
    LatencyMeasured,
    UtteranceCompleted,
)
from core.events.translation import TranslationCompleted, TranslationStarted
from core.models.latency import PipelineStage
from services.latency import LatencyMonitor
from tests.conftest import make_frame, record_all

SPEECH_END_MS = 20.0
"""When the scripted speaker stops talking, and the waiting clock starts."""


def at(offset_ms: float, base: float) -> float:
    """Absolute perf_counter value ``offset_ms`` after ``base``."""
    return base + offset_ms / 1000.0


def waited_ms(stt_ms: float = 100.0, translation_ms: float = 200.0) -> float:
    """How long the user waited after finishing the utterance.

    The wait ends when the result is on screen, not when the utterance is closed
    off: a spoken prompt keeps its correlation alive for the seconds it is being
    listened to, and that is not waiting.
    """
    return stt_ms + translation_ms


async def run_utterance(
    bus: EventBus,
    correlation_id: UUID,
    *,
    base: float,
    stt_ms: float = 100.0,
    translation_ms: float = 200.0,
    total_ms: float = 400.0,
    pipeline: PipelineId = PipelineId.INBOUND,
) -> None:
    """Publish a full sequence of stage events with controlled timings."""
    cid, source, target = correlation_id, pipeline.source_language, pipeline.target_language
    bus.publish(SpeechStarted(correlation_id=cid, pipeline=pipeline, created_at=base))
    bus.publish(
        SpeechEnded(
            correlation_id=cid, pipeline=pipeline, created_at=at(20, base), duration_ms=20.0
        )
    )
    bus.publish(
        UtteranceCaptured(
            correlation_id=cid, pipeline=pipeline, created_at=at(20, base), frame=make_frame()
        )
    )
    bus.publish(
        TranscriptionStarted(
            correlation_id=cid, pipeline=pipeline, created_at=at(20, base), language=source
        )
    )
    bus.publish(
        TranscriptFinalized(
            correlation_id=cid,
            pipeline=pipeline,
            created_at=at(20 + stt_ms, base),
            text="text",
            language=source,
            confidence=0.9,
            duration_ms=1000.0,
        )
    )
    bus.publish(
        TranslationStarted(
            correlation_id=cid,
            pipeline=pipeline,
            created_at=at(20 + stt_ms, base),
            source_language=source,
            target_language=target,
        )
    )
    bus.publish(
        TranslationCompleted(
            correlation_id=cid,
            pipeline=pipeline,
            created_at=at(20 + stt_ms + translation_ms, base),
            source_text="text",
            translated_text="текст",
            source_language=source,
            target_language=target,
        )
    )
    bus.publish(
        UtteranceCompleted(correlation_id=cid, pipeline=pipeline, created_at=at(total_ms, base))
    )
    await bus.drain()


async def test_measures_every_stage(bus: EventBus) -> None:
    listener = record_all(bus)
    monitor = LatencyMonitor(bus)
    monitor.start()
    base = time.perf_counter()
    await run_utterance(bus, new_correlation_id(), base=base)

    measured = {e.stage: e.elapsed_ms for e in listener.of(LatencyMeasured)}  # type: ignore[attr-defined]
    assert measured[PipelineStage.AUDIO_CAPTURE] == pytest.approx(20.0)
    assert measured[PipelineStage.STT] == pytest.approx(100.0)
    assert measured[PipelineStage.TRANSLATION] == pytest.approx(200.0)
    assert measured[PipelineStage.END_TO_END] == pytest.approx(waited_ms())


async def test_stages_are_grouped_by_correlation_id(bus: EventBus) -> None:
    """Two utterances in flight must not mix their timings."""
    listener = record_all(bus)
    monitor = LatencyMonitor(bus)
    monitor.start()
    base = time.perf_counter()
    first, second = new_correlation_id(), new_correlation_id()
    await run_utterance(bus, first, base=base, stt_ms=100.0, total_ms=300.0)
    await run_utterance(bus, second, base=base, stt_ms=500.0, total_ms=900.0)

    by_id: dict[UUID, float] = {
        e.correlation_id: e.elapsed_ms  # type: ignore[attr-defined]
        for e in listener.of(LatencyMeasured)
        if e.stage is PipelineStage.END_TO_END  # type: ignore[attr-defined]
    }
    assert by_id[first] == pytest.approx(waited_ms(stt_ms=100.0))
    assert by_id[second] == pytest.approx(waited_ms(stt_ms=500.0))


async def test_budget_violation_names_the_slowest_stage(bus: EventBus) -> None:
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    base = time.perf_counter()
    await run_utterance(
        bus, new_correlation_id(), base=base, stt_ms=400.0, translation_ms=2000.0, total_ms=2500.0
    )

    exceeded = listener.of(LatencyBudgetExceeded)
    assert len(exceeded) == 1
    assert exceeded[0].slowest_stage is PipelineStage.TRANSLATION  # type: ignore[attr-defined]
    assert exceeded[0].total_ms == pytest.approx(  # type: ignore[attr-defined]
        waited_ms(stt_ms=400.0, translation_ms=2000.0)
    )


async def test_listening_to_the_prompt_is_not_waiting_for_it(bus: EventBus) -> None:
    """A four second prompt is four seconds of listening, not of latency.

    The utterance stays open until the sound ends, so measuring to its close
    would report every spoken prompt as a budget violation.
    """
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    base = time.perf_counter()
    cid = new_correlation_id()
    common = {"correlation_id": cid, "pipeline": PipelineId.OUTBOUND}

    outbound = PipelineId.OUTBOUND
    bus.publish(SpeechEnded(**common, created_at=at(20, base), duration_ms=20.0))  # type: ignore[arg-type]
    bus.publish(
        TranslationCompleted(
            correlation_id=cid,
            pipeline=outbound,
            created_at=at(500, base),
            source_text="текст",
            translated_text="text",
            source_language=outbound.source_language,
            target_language=outbound.target_language,
        )
    )
    bus.publish(PrompterPlaybackStarted(**common, created_at=at(700, base), text="text"))  # type: ignore[arg-type]
    # The phrase then plays for four seconds before the utterance is closed.
    bus.publish(UtteranceCompleted(**common, created_at=at(4700, base)))  # type: ignore[arg-type]
    await bus.drain()

    measured = {
        e.stage: e.elapsed_ms  # type: ignore[attr-defined]
        for e in listener.of(LatencyMeasured)
    }
    assert measured[PipelineStage.END_TO_END] == pytest.approx(680.0)
    assert not listener.of(LatencyBudgetExceeded)


async def test_the_budget_measures_waiting_not_talking(bus: EventBus) -> None:
    """A long sentence is not a slow one.

    The two second budget is about the pause after an utterance, so the clock
    starts when the speaker stops, not when they start.
    """
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    base = time.perf_counter()
    cid = new_correlation_id()
    common = {"correlation_id": cid, "pipeline": PipelineId.INBOUND}

    bus.publish(SpeechStarted(**common, created_at=base))  # type: ignore[arg-type]
    bus.publish(
        SpeechEnded(**common, created_at=at(9000, base), duration_ms=9000.0)  # type: ignore[arg-type]
    )
    bus.publish(UtteranceCompleted(**common, created_at=at(9800, base)))  # type: ignore[arg-type]
    await bus.drain()

    measured = [
        e for e in listener.of(LatencyMeasured) if e.stage is PipelineStage.END_TO_END  # type: ignore[attr-defined]
    ]
    assert measured[0].elapsed_ms == pytest.approx(800.0)  # type: ignore[attr-defined]
    assert listener.count(LatencyBudgetExceeded) == 0, "nine seconds of speech is not a violation"


async def test_processing_after_speech_still_counts(bus: EventBus) -> None:
    """Slowness after the speaker stops is exactly what the budget is for."""
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    base = time.perf_counter()
    cid = new_correlation_id()
    common = {"correlation_id": cid, "pipeline": PipelineId.OUTBOUND}

    bus.publish(SpeechStarted(**common, created_at=base))  # type: ignore[arg-type]
    bus.publish(
        SpeechEnded(**common, created_at=at(1000, base), duration_ms=1000.0)  # type: ignore[arg-type]
    )
    bus.publish(UtteranceCompleted(**common, created_at=at(4000, base)))  # type: ignore[arg-type]
    await bus.drain()

    assert listener.count(LatencyBudgetExceeded) == 1


async def test_a_discarded_utterance_raises_no_warning(bus: EventBus) -> None:
    """Noise that recognition threw away says nothing about how fast we are."""
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    base = time.perf_counter()
    cid = new_correlation_id()
    common = {"correlation_id": cid, "pipeline": PipelineId.INBOUND}

    bus.publish(SpeechStarted(**common, created_at=base))  # type: ignore[arg-type]
    bus.publish(
        SpeechEnded(**common, created_at=at(100, base), duration_ms=100.0)  # type: ignore[arg-type]
    )
    bus.publish(
        UtteranceCompleted(**common, created_at=at(9000, base), succeeded=False)  # type: ignore[arg-type]
    )
    await bus.drain()

    assert listener.count(LatencyBudgetExceeded) == 0
    assert listener.count(LatencyMeasured) >= 1, "the timing is still recorded"


async def test_no_violation_within_budget(bus: EventBus) -> None:
    listener = record_all(bus)
    monitor = LatencyMonitor(bus, budget_ms=2000.0)
    monitor.start()
    await run_utterance(bus, new_correlation_id(), base=time.perf_counter(), total_ms=900.0)
    assert listener.count(LatencyBudgetExceeded) == 0


async def test_completed_utterances_are_forgotten(bus: EventBus) -> None:
    monitor = LatencyMonitor(bus)
    monitor.start()
    await run_utterance(bus, new_correlation_id(), base=time.perf_counter())
    assert monitor.tracked_count == 0


async def test_stale_tracks_are_evicted(bus: EventBus) -> None:
    """An utterance that never completes must not leak."""
    monitor = LatencyMonitor(bus, sample_ttl_ms=50.0)
    monitor.start()
    base = time.perf_counter()
    abandoned = new_correlation_id()
    bus.publish(
        SpeechStarted(correlation_id=abandoned, pipeline=PipelineId.INBOUND, created_at=base)
    )
    await bus.drain()
    assert monitor.tracked_count == 1

    await run_utterance(bus, new_correlation_id(), base=at(1000, base), total_ms=100.0)
    assert monitor.tracked_count == 0


async def test_monitor_ignores_its_own_events(bus: EventBus) -> None:
    """Measuring a measurement would be an endless loop."""
    monitor = LatencyMonitor(bus)
    monitor.start()
    bus.publish(
        LatencyMeasured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            stage=PipelineStage.STT,
            elapsed_ms=1.0,
        )
    )
    await bus.drain()
    assert monitor.tracked_count == 0


async def test_stop_clears_pending_tracks(bus: EventBus) -> None:
    monitor = LatencyMonitor(bus)
    monitor.start()
    bus.publish(SpeechStarted(correlation_id=new_correlation_id(), pipeline=PipelineId.INBOUND))
    await bus.drain()
    monitor.stop()
    assert monitor.tracked_count == 0
