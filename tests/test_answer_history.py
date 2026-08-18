"""Going back to an answer that was replaced, and the user's own text.

Both exist for the same reason: what is on screen while somebody waits must be
what the user chose to have there, not whatever arrived last.
"""

from __future__ import annotations

import pytest

from tests.conftest import SignalSpy
from ui.panels.answer_panel import AnswerPanel
from ui.widgets.answer_history import AnswerHistory

pytestmark = pytest.mark.usefixtures("qt_app")

FIRST = ("I use CUDA for the backprojection.", "Я использую CUDA.")
SECOND = ("It is the slowest step.", "Это самый медленный шаг.")
THIRD = ("About four seconds per slice.", "Около четырёх секунд на срез.")


def filled(*answers: tuple[str, str]) -> tuple[AnswerHistory, SignalSpy]:
    """A history holding the answers, with what it showed recorded."""
    history = AnswerHistory()
    spy = SignalSpy()
    history.shown.connect(spy)
    for english, russian in answers:
        history.add(english, russian)
    return history, spy


# -- walking back and forth ------------------------------------------------


def test_a_new_answer_is_the_one_shown() -> None:
    _, spy = filled(FIRST, SECOND)

    assert spy.last == SECOND


def test_the_previous_answer_can_be_reached_again() -> None:
    """The reason for all of it: the answer the user was about to say."""
    history, spy = filled(FIRST, SECOND)

    history._back.click()

    assert spy.last == FIRST
    assert not history.is_live


def test_the_newest_can_be_returned_to() -> None:
    history, spy = filled(FIRST, SECOND)
    history._back.click()

    history._forward.click()

    assert spy.last == SECOND
    assert history.is_live


def test_the_ends_are_not_walked_off() -> None:
    history, spy = filled(FIRST)

    history._back.click()
    history._forward.click()

    assert len(spy.calls) == 1
    assert not history._back.isEnabled()
    assert not history._forward.isEnabled()


def test_a_new_answer_does_not_move_what_is_being_read() -> None:
    """A stray remark must not take the answer out from under the user."""
    history, spy = filled(FIRST, SECOND)
    history._back.click()

    history.add(*THIRD)

    assert spy.last == FIRST, "the answer being read stays on screen"
    assert history._forward.isEnabled()


def test_the_position_says_there_is_something_newer() -> None:
    history, _ = filled(FIRST, SECOND)

    history._back.click()

    assert "1 из 2" in history._position.text()
    assert "новее" in history._position.text()


def test_clearing_forgets_everything() -> None:
    history, _ = filled(FIRST, SECOND)

    history.clear()

    assert not history._back.isEnabled()
    assert not history._forward.isEnabled()


# -- the panel it lives in -------------------------------------------------


def test_the_panel_keeps_every_answer_it_was_given() -> None:
    panel = AnswerPanel()

    panel.show_answer(*FIRST)
    panel.show_answer(*SECOND)
    panel._history._back.click()

    assert panel._english.text() == FIRST[0]
    assert panel._russian.text() == FIRST[1]


def test_a_phrase_the_user_said_is_kept_too() -> None:
    """It is a thing to say, and it is replaced by the next one just the same."""
    panel = AnswerPanel()

    panel.show_prompt("I am working on reconstruction.")
    panel.show_answer(*SECOND)
    panel._history._back.click()

    assert panel._english.text() == "I am working on reconstruction."


def test_the_voice_does_not_overwrite_an_older_answer_being_read() -> None:
    """The prompter is speaking the newest one; the user is reading another."""
    panel = AnswerPanel()
    panel.show_answer(*FIRST)
    panel.show_answer(*SECOND)
    panel._history._back.click()

    panel.show_playing(SECOND[0])
    panel.highlight_word(0, 2)

    assert panel._english.text() == FIRST[0]
    assert "звучит" in panel._controls.state


def test_the_voice_still_marks_words_on_the_newest_answer() -> None:
    panel = AnswerPanel()
    panel.show_answer(*FIRST)

    panel.show_playing(FIRST[0])
    panel.highlight_word(0, 3)

    assert "<span" in panel._english.text()


def test_clearing_the_panel_empties_the_history() -> None:
    panel = AnswerPanel()
    panel.show_answer(*FIRST)

    panel.clear()

    assert panel._english.text() == "—"
    assert not panel._history._back.isEnabled()


# -- the user's own text ---------------------------------------------------


def test_the_reading_window_keeps_what_was_pasted() -> None:
    from ui.dialogs.reading_dialog import ReadingDialog

    window = ReadingDialog()

    window._text.setPlainText("Good morning. My name is Sergey.")

    assert window.text == "Good morning. My name is Sergey."
    window.close()


def test_the_reading_text_is_a_column_in_the_middle_of_the_window() -> None:
    """A line the eye takes in without moving the head, with equal margins."""
    from PySide6.QtWidgets import QApplication

    from ui.dialogs.reading_dialog import ReadingDialog

    window = ReadingDialog()
    window.resize(1600, 800)
    window.show()
    QApplication.processEvents()

    column = window._text.geometry()
    assert column.width() <= window._text.maximumWidth() < 1000
    assert abs((column.x() + column.width() / 2) - window.width() / 2) < 20
    window.close()


def test_a_long_text_scrolls_rather_than_being_cut_off() -> None:
    from PySide6.QtWidgets import QApplication

    from ui.dialogs.reading_dialog import ReadingDialog

    window = ReadingDialog()
    window.resize(880, 400)
    window.show()

    window._text.setPlainText("Good morning. My name is Sergey. " * 60)
    QApplication.processEvents()

    assert window._text.verticalScrollBar().maximum() > 0
    window.close()
