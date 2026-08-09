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
from tests.harness import Harness, build_harness, speak_into
from ui.event_bridge import EventBridge

PHRASE = "one two three"

_BARGE_IN_MS_PER_CHARACTER = 20.0
"""Long enough to interrupt a six word prompt partway: about 140 ms per word."""

_BARGE_IN_SILENCE_S = 0.5
"""Covers three of those words, so a highlight that kept running would show."""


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


async def test_barge_in_stops_the_highlighting(bus: EventBus) -> None:
    """The prompt stays on screen; only the moving highlight goes away."""
    # The phrase has to be long enough that the interruption lands inside it,
    # and the wait afterwards longer than the gap between two words - otherwise
    # no further word was due anyway and the test proves nothing.
    harness = await build_harness(bus, ms_per_character=_BARGE_IN_MS_PER_CHARACTER)
    try:
        harness.outbound_stt.push("довольно длинная фраза для подсказки")
        harness.bus.publish(
            UtteranceCaptured(
                correlation_id=new_correlation_id(),
                pipeline=PipelineId.OUTBOUND,
                frame=make_frame(),
            )
        )
        await _drain_until(harness.listener, bus, 1)
        before = len(_spoken(harness.listener))

        bus.publish(
            StopPlaybackRequested(
                pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.BARGE_IN
            )
        )
        await bus.drain()
        await asyncio.sleep(_BARGE_IN_SILENCE_S)
        await bus.drain()

        spoken = _spoken(harness.listener)
        assert 0 < before < 6, "the phrase must be interrupted partway, not after it ends"
        assert len(spoken) == before
    finally:
        await harness.shutdown()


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
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_playing("one two three")

    panel.highlight_word(4, 7)
    marked = panel._english.text()

    assert marked.count("<span") == 1
    assert ">two</span>" in marked


def test_the_panel_escapes_a_marked_phrase(qt_app: object) -> None:
    """A translation is model output and may contain characters that are markup.

    All three parts carry some: the text before the marked word, the word
    itself, and the text after it. Leaving any one of them unescaped has to
    break this, which it would not if only one of them held a special character.
    """
    from ui.panels.answer_panel import AnswerPanel
    from ui.theme import SPOKEN_WORD_STYLE

    panel = AnswerPanel()
    panel.show_playing("a & b <c> d < e")

    panel.highlight_word(6, 9)

    assert panel._english.text() == (
        f'a &amp; b <span style="{SPOKEN_WORD_STYLE}">&lt;c&gt;</span> d &lt; e'
    )


def test_the_panel_escapes_a_phrase_with_nothing_marked(qt_app: object) -> None:
    """The state every prompt is in before its first word is pronounced."""
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()

    panel.show_prompt("x <y> & z")

    assert panel._english.text() == "x &lt;y&gt; &amp; z"


def test_an_apostrophe_survives_the_end_of_playback(qt_app: object) -> None:
    """Spoken English is full of them, and they were shown as "&#x27;".

    Qt decides between markup and plain text by looking for tags. Once the
    prompter stops there is no highlight and therefore no tag, so an escaped
    quote was displayed literally instead of being rendered.
    """
    from PySide6.QtCore import Qt

    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_answer("That's a good question — I'm still exploring.", "Хороший вопрос.")

    panel.show_finished(2000.0)

    assert panel._english.textFormat() is Qt.TextFormat.RichText
    assert "&#x27;" not in panel._english.text()
    assert "I'm still exploring" in panel._english.text()


def test_an_apostrophe_survives_the_highlight_too(qt_app: object) -> None:
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_answer("I'm sure", "Уверен")

    panel.highlight_word(0, 3)

    assert "&#x27;" not in panel._english.text()


@pytest.mark.parametrize("span", [(-1, 3), (5, 2), (0, 999)])
def test_the_panel_ignores_a_range_outside_the_phrase(
    qt_app: object, span: tuple[int, int]
) -> None:
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_playing("one two")

    panel.highlight_word(*span)

    assert "<span" not in panel._english.text()
