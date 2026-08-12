"""The word the mouse has come to rest on.

Pronouncing a whole analysis is the wrong offer: the user can read it, and what
they cannot do is say a particular word in it. Pointing at that word is the
smallest way to ask, and it costs nothing to ask again.

Two things make pointing usable rather than noisy. Nothing happens while the
cursor is travelling - crossing a line on the way to somewhere else would fire a
word every few pixels - and a word already spoken is not spoken again until the
cursor has been somewhere else.

Where the cursor is not on a word at all, there is no word: Qt maps a point
below the text or past the end of a line onto the nearest character, which would
otherwise pronounce the last word of the paragraph at anyone hovering near it.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QPlainTextEdit

from config import settings

logger = logging.getLogger(__name__)

_EDGE = 4
"""Pixels of slack around a word, so its last letter is not a dead zone."""


class WordHover(QObject):
    """Watches a text view and reports the word the mouse settles on."""

    word_hovered = Signal(str)

    _enabled = False
    """Declared on the class, not only in the instance, on purpose.

    Qt keeps routing events here while the widgets around it are being torn
    down, by which time Python may have emptied the instance. Falling back to
    "off" makes that a filter that does nothing, rather than an exception
    printed from inside a destructor.
    """

    def __init__(
        self,
        view: QPlainTextEdit,
        *,
        settle_ms: int = settings.WORD_HOVER_SETTLE_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._view = view
        self._pending = ""
        self._spoken = ""
        self._enabled = False
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(settle_ms)
        self._settle.timeout.connect(self._on_settled)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    @property
    def is_enabled(self) -> bool:
        """Whether pointing at a word currently does anything."""
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Switch pointing on or off, forgetting what was last spoken."""
        self._enabled = enabled
        self._forget()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        """Follow the mouse over the text, and let go when it leaves."""
        if not self._enabled:
            return super().eventFilter(watched, event)
        if event.type() is QEvent.Type.MouseMove:
            self._aim(event.position().toPoint())  # type: ignore[attr-defined]
        elif event.type() in (QEvent.Type.Leave, QEvent.Type.Wheel):
            self._forget()
        return super().eventFilter(watched, event)

    # -- internals ---------------------------------------------------------

    def _aim(self, point: QPoint) -> None:
        """Start the clock on a new word; a word already spoken restarts nothing."""
        word = self.word_at(point)
        if word == self._pending:
            return
        self._pending = word
        if word and word != self._spoken:
            self._settle.start()
        else:
            self._settle.stop()

    def _on_settled(self) -> None:
        """The cursor stayed. That is the word being asked about."""
        word = self._pending
        if not word or word == self._spoken:
            return
        self._spoken = word
        self.word_hovered.emit(word)

    def _forget(self) -> None:
        """The mouse left, so the same word may be asked about again."""
        self._settle.stop()
        self._pending = ""
        self._spoken = ""

    def word_at(self, point: QPoint) -> str:
        """The word under the point, or nothing when the point is off the text."""
        cursor = self._view.cursorForPosition(point)
        caret = self._view.cursorRect(cursor)
        if not caret.top() - _EDGE <= point.y() <= caret.bottom() + _EDGE:
            return ""
        cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        if not self._within(cursor, point):
            return ""
        return _spoken_form(cursor.selectedText())

    def _within(self, cursor: QTextCursor, point: QPoint) -> bool:
        """Whether the point is on the selected word rather than beside it."""
        edges = QTextCursor(cursor)
        edges.setPosition(cursor.selectionStart())
        left = self._view.cursorRect(edges).left()
        edges.setPosition(cursor.selectionEnd())
        right = self._view.cursorRect(edges).right()
        return left - _EDGE <= point.x() <= right + _EDGE


def _spoken_form(selection: str) -> str:
    """A word worth pronouncing, or nothing.

    Punctuation and digits are selected as "words" by Qt and are not ones: a
    voice reading a full stop out loud teaches nobody anything.
    """
    word = selection.strip().strip("’'\"-—–,.;:!?()[]{}")
    return word if any(character.isalpha() for character in word) else ""
