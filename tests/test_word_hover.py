"""Pronouncing the word the mouse is pointing at.

Real mouse movement cannot be produced in an offscreen test, so what is driven
here is everything the mouse would drive: which word a point lands on, and what
the settling does with it.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QPlainTextEdit

from tests.conftest import SignalSpy
from ui.widgets.word_hover import WordHover

pytestmark = pytest.mark.usefixtures("qt_app")

TEXT = "The author argues that reconstruction is slow, and offers a remedy."


def view(text: str = TEXT) -> QPlainTextEdit:
    """A laid-out read-only view, the shape the analysis arrives in."""
    widget = QPlainTextEdit()
    widget.setReadOnly(True)
    widget.setPlainText(text)
    widget.resize(600, 200)
    widget.show()
    return widget


def point_at(widget: QPlainTextEdit, index: int) -> QPoint:
    """A point inside the character at ``index``."""
    cursor = QTextCursor(widget.document())
    cursor.setPosition(index)
    rect = widget.cursorRect(cursor)
    return QPoint(rect.left() + 2, rect.center().y())


# -- which word a point lands on -------------------------------------------


def test_the_word_under_the_point_is_the_one_returned() -> None:
    widget = view()
    hover = WordHover(widget)

    assert hover.word_at(point_at(widget, TEXT.index("reconstruction") + 3)) == "reconstruction"
    widget.close()


def test_a_word_keeps_its_letters_and_loses_its_punctuation() -> None:
    """A voice reading a full stop out loud teaches nobody anything."""
    widget = view()
    hover = WordHover(widget)

    assert hover.word_at(point_at(widget, TEXT.index("remedy") + 2)) == "remedy"
    widget.close()


def test_nothing_is_pointed_at_below_the_text() -> None:
    """Qt maps a point below the text onto the last character; that is not a word."""
    widget = view()
    hover = WordHover(widget)

    assert hover.word_at(QPoint(20, widget.height() - 5)) == ""
    widget.close()


def test_nothing_is_pointed_at_past_the_end_of_a_line() -> None:
    widget = view()
    hover = WordHover(widget)

    assert hover.word_at(QPoint(widget.width() - 5, point_at(widget, 0).y())) == ""
    widget.close()


# -- what settling does with it --------------------------------------------


def hover_over(hover: WordHover, word: str) -> None:
    """Aim at a word and let the clock run out on it."""
    hover._pending = word
    hover._on_settled()


def test_the_word_settled_on_is_the_one_asked_about() -> None:
    hover = WordHover(view())
    hover.set_enabled(True)
    spy = SignalSpy()
    hover.word_hovered.connect(spy)

    hover_over(hover, "reconstruction")

    assert spy.last == ("reconstruction",)


def test_the_same_word_is_not_repeated_while_the_mouse_rests_on_it() -> None:
    """Resting is one question, not a stream of them."""
    hover = WordHover(view())
    hover.set_enabled(True)
    spy = SignalSpy()
    hover.word_hovered.connect(spy)

    hover_over(hover, "remedy")
    hover_over(hover, "remedy")

    assert len(spy.calls) == 1


def test_leaving_and_coming_back_asks_again() -> None:
    """Asking twice is the point: it is how a word is practised."""
    hover = WordHover(view())
    hover.set_enabled(True)
    spy = SignalSpy()
    hover.word_hovered.connect(spy)

    hover_over(hover, "remedy")
    hover.set_enabled(True)
    hover_over(hover, "remedy")

    assert len(spy.calls) == 2


def test_switching_it_off_forgets_where_the_mouse_was() -> None:
    hover = WordHover(view())
    hover.set_enabled(True)
    hover_over(hover, "remedy")

    hover.set_enabled(False)

    assert not hover.is_enabled


# -- the column it lives in ------------------------------------------------


def test_only_a_column_meant_to_be_spoken_listens_for_the_mouse() -> None:
    """A translation is quoted or read off the screen, not said out loud."""
    from ui.widgets.text_tool import TextToolColumn

    quiet = TextToolColumn("Перевод", hint="", action="a", source_label="", result_label="")
    spoken = TextToolColumn(
        "Разбор", hint="", action="a", source_label="", result_label="", speakable=True
    )

    assert quiet._hover is None
    assert spoken._hover is not None


def test_the_column_asks_for_the_word_that_was_pointed_at() -> None:
    from ui.widgets.text_tool import TextToolColumn

    column = TextToolColumn(
        "Разбор", hint="", action="a", source_label="", result_label="", speakable=True
    )
    spy = SignalSpy()
    column.speak_requested.connect(spy)

    column._on_word_hovered("reconstruction")

    assert spy.last == ("reconstruction",)
    assert "reconstruction" in column._state.text()
