"""Highlighting the spoken word: the clock, the ordering and the interruptions."""

from __future__ import annotations

import asyncio
from typing import cast

import pytest

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.prompter import PrompterWordSpoken, StopPlaybackRequested
from core.models.enums import PlaybackStopReason
from core.models.speech import WordMark
from pipeline.karaoke import KaraokeScheduler
from services.tts.word_marks import lay_out
from tests.conftest import Recorder, SignalSpy, make_frame
from tests.harness import Harness, speak_into
from ui.event_bridge import EventBridge

PHRASE = "one two three"


def _marks(total_ms: float = 120.0) -> tuple[WordMark, ...]:
    return lay_out(PHRASE, total_ms)


def _spoken(recorder: Recorder) -> list[PrompterWordSpoken]:
    return cast(list[PrompterWordSpoken], recorder.of(PrompterWordSpoken))


async def _drain_until(recorder: Recorder, bus: EventBus, count: int) -> None:
    """Wait for the scheduler's own timers, not just the bus queue."""

    async def wait() -> None:
        while len(_spoken(recorder)) < count:
            await asyncio.sleep(0.005)
            await bus.drain()

    await asyncio.wait_for(wait(), timeout=5)


# -- the clock -------------------------------------------------------------


async def test_nothing_is_announced_before_the_sound_starts(
    bus: EventBus, recorder: Recorder
) -> None:
    """Synthesis runs far ahead of playback, so marks must be held back."""
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())

    for mark in _marks():
        scheduler.take(mark)
    await asyncio.sleep(0.05)
    await bus.drain()

    assert not _spoken(recorder)
    scheduler.cancel()


async def test_the_words_are_announced_in_order(bus: EventBus, recorder: Recorder) -> None:
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    marks = _marks()

    for mark in marks:
        scheduler.take(mark)
    scheduler.playback_started()
    await _drain_until(recorder, bus, len(marks))

    said = [event.word.text_of(PHRASE) for event in _spoken(recorder)]
    assert said == ["one", "two", "three"]
    scheduler.cancel()


async def test_the_first_word_is_announced_at_once(bus: EventBus, recorder: Recorder) -> None:
    """Its offset is zero, so waiting for it would be waiting for nothing."""
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    scheduler.take(_marks(4000.0)[0])
    scheduler.playback_started()

    await _drain_until(recorder, bus, 1)

    assert _spoken(recorder)[0].word.index == 0
    scheduler.cancel()


async def test_a_late_mark_is_announced_rather_than_skipped(
    bus: EventBus, recorder: Recorder
) -> None:
    """Catching up within a word beats leaving the reader nothing to follow."""
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    scheduler.playback_started()
    await asyncio.sleep(0.08)

    for mark in _marks(20.0):
        scheduler.take(mark)
    await _drain_until(recorder, bus, 3)

    assert len(_spoken(recorder)) == 3
    scheduler.cancel()


async def test_marks_arriving_after_the_clock_still_get_scheduled(
    bus: EventBus, recorder: Recorder
) -> None:
    """The online voice reports boundaries while the audio is already playing."""
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    scheduler.playback_started()

    for mark in _marks():
        scheduler.take(mark)
        await asyncio.sleep(0.01)
    await _drain_until(recorder, bus, 3)

    assert [event.word.index for event in _spoken(recorder)] == [0, 1, 2]
    scheduler.cancel()


# -- interruptions ---------------------------------------------------------


async def test_cancelling_stops_the_highlighting(bus: EventBus, recorder: Recorder) -> None:
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    for mark in _marks(4000.0):
        scheduler.take(mark)
    scheduler.playback_started()
    await _drain_until(recorder, bus, 1)

    scheduler.cancel()
    await asyncio.sleep(0.05)
    await bus.drain()

    assert len(_spoken(recorder)) == 1
    assert not scheduler.is_running


async def test_a_new_phrase_drops_what_was_left_of_the_previous_one(
    bus: EventBus, recorder: Recorder
) -> None:
    bus.subscribe(PrompterWordSpoken, recorder)
    scheduler = KaraokeScheduler(bus)
    scheduler.begin(new_correlation_id())
    for mark in _marks(4000.0):
        scheduler.take(mark)
    scheduler.playback_started()
    await _drain_until(recorder, bus, 1)

    scheduler.begin(new_correlation_id())
    scheduler.take(lay_out("next", 10.0)[0])
    scheduler.playback_started()
    await _drain_until(recorder, bus, 2)
    await asyncio.sleep(0.05)
    await bus.drain()

    said = [event.word.index for event in _spoken(recorder)]
    assert said == [0, 0], "the abandoned phrase must not keep highlighting"
    scheduler.cancel()


# -- through the pipeline --------------------------------------------------


async def test_a_prompt_highlights_its_words(harness: Harness) -> None:
    await speak_into(harness, PipelineId.OUTBOUND, "привет мир")

    spoken = _spoken(harness.listener)

    assert spoken, "the prompt must be highlighted while it is spoken"
    assert [event.word.index for event in spoken] == sorted(
        event.word.index for event in spoken
    )
    assert all(event.pipeline is PipelineId.OUTBOUND for event in spoken)


async def test_barge_in_stops_the_highlighting(harness: Harness) -> None:
    """The prompt stays on screen; only the moving highlight goes away."""
    harness.outbound_stt.push("довольно длинная фраза для подсказки")
    harness.bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )
    # Interrupt while the phrase is still being heard, not after it ended.
    await _drain_until(harness.listener, harness.bus, 1)
    before = len(_spoken(harness.listener))

    harness.bus.publish(
        StopPlaybackRequested(
            pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.BARGE_IN
        )
    )
    await harness.bus.drain()
    await asyncio.sleep(0.1)
    await harness.bus.drain()

    assert len(_spoken(harness.listener)) == before
    assert before > 0, "some of the phrase must have been highlighted first"


# -- the interface ---------------------------------------------------------


async def test_the_bridge_reports_the_character_range(
    bus: EventBus, bridge: EventBridge
) -> None:
    spy = SignalSpy()
    bridge.word_spoken.connect(spy)

    bus.publish(
        PrompterWordSpoken(
            pipeline=PipelineId.OUTBOUND,
            word=WordMark(index=1, start=4, end=7, offset_ms=40.0, duration_ms=40.0),
        )
    )
    await bus.drain()

    assert spy.last == (4, 7)


def test_the_panel_marks_only_the_spoken_word(qt_app: object) -> None:
    from ui.panels.prompter_panel import PrompterPanel

    panel = PrompterPanel()
    panel.show_playing("one two three")

    panel.highlight_word(4, 7)
    marked = panel._prompt.text()

    assert marked.count("<span") == 1
    assert ">two</span>" in marked


def test_the_panel_escapes_the_phrase(qt_app: object) -> None:
    """A translation is model output and may contain characters that are markup."""
    from ui.panels.prompter_panel import PrompterPanel

    panel = PrompterPanel()
    panel.show_playing("a < b & c")

    panel.highlight_word(0, 1)

    assert "&lt;" in panel._prompt.text()
    assert "&amp;" in panel._prompt.text()


@pytest.mark.parametrize("span", [(-1, 3), (5, 2), (0, 999)])
def test_the_panel_ignores_a_range_outside_the_phrase(
    qt_app: object, span: tuple[int, int]
) -> None:
    from ui.panels.prompter_panel import PrompterPanel

    panel = PrompterPanel()
    panel.show_playing("one two")

    panel.highlight_word(*span)

    assert "<span" not in panel._prompt.text()
