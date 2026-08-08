"""Placing words along the audio of a phrase."""

from __future__ import annotations

from itertools import pairwise

import pytest

from services.tts.word_marks import lay_out, locate, spans_of

PHRASE = "An asynchronous algorithm reduces the latency."


# -- finding the words -----------------------------------------------------


def test_words_keep_their_punctuation() -> None:
    """Highlighting "latency" without its full stop would look like a glitch."""
    spans = spans_of(PHRASE)
    assert [PHRASE[a:b] for a, b in spans] == [
        "An", "asynchronous", "algorithm", "reduces", "the", "latency.",
    ]


def test_runs_of_whitespace_do_not_produce_empty_words() -> None:
    spaced = "  two   words \n"
    assert [spaced[a:b] for a, b in spans_of(spaced)] == ["two", "words"]


def test_a_phrase_without_words_has_no_spans() -> None:
    assert spans_of("   ") == ()


# -- spreading them over the audio -----------------------------------------


def test_the_marks_cover_the_whole_phrase() -> None:
    marks = lay_out(PHRASE, 3000.0)

    assert len(marks) == len(spans_of(PHRASE))
    assert [mark.text_of(PHRASE) for mark in marks[:2]] == ["An", "asynchronous"]
    assert [mark.index for mark in marks] == list(range(len(marks)))


def test_the_marks_run_from_zero_to_the_measured_duration() -> None:
    """A highlight that stops early leaves the reader without a cue."""
    marks = lay_out(PHRASE, 3000.0)

    assert marks[0].offset_ms == pytest.approx(0.0)
    assert marks[-1].end_ms == pytest.approx(3000.0)


def test_the_marks_do_not_overlap_or_leave_gaps() -> None:
    marks = lay_out(PHRASE, 3000.0)

    for earlier, later in pairwise(marks):
        assert earlier.end_ms == pytest.approx(later.offset_ms)


def test_a_longer_word_is_given_more_time() -> None:
    marks = lay_out("a considerably", 1000.0)
    assert marks[1].duration_ms > marks[0].duration_ms


def test_nothing_is_produced_without_audio() -> None:
    assert lay_out(PHRASE, 0.0) == ()
    assert lay_out("", 1000.0) == ()


def test_the_layout_survives_a_one_word_phrase() -> None:
    marks = lay_out("Yes.", 400.0)
    assert len(marks) == 1
    assert marks[0].duration_ms == pytest.approx(400.0)


# -- placing a word an engine reported -------------------------------------


def test_a_reported_word_is_located_in_the_phrase() -> None:
    assert locate(PHRASE, "algorithm") == (16, 25)


def test_a_repeated_word_advances_instead_of_matching_the_first_one() -> None:
    """Otherwise every "the" in a phrase would highlight the same one."""
    phrase = "the first and the second"
    first = locate(phrase, "the")
    assert first == (0, 3)
    assert locate(phrase, "the", after=first[1]) == (14, 17)


def test_a_word_that_is_not_there_is_not_placed() -> None:
    assert locate(PHRASE, "missing") is None
    assert locate(PHRASE, "") is None
