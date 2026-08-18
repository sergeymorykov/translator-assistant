"""A text of the user's own, kept where their eyes already are.

Something prepared beforehand and read out during the meeting: an opening, a
description of the work, an answer written out in advance. It is not translated,
analysed or sent anywhere - the application only holds it up to be read.

Two things follow from what it is for. The text is a centred column of a width
the eye can take in one line, because a paragraph running the whole width of a
monitor is read by moving the head. And it scrolls, because a prepared text is
longer than a screen and the part being read has to be brought to the middle
rather than hunted for at the bottom.

Editable rather than read-only: pasting into it is how the text gets there, and
correcting a word before saying it should not need another window.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.theme import READING_TEXT_STYLE, STYLESHEET

_TITLE = "Мой текст"

_HINT = (
    "Вставьте сюда то, что собираетесь прочитать. Текст держится по центру, "
    "прокручивайте колесом или стрелками. Никуда не отправляется."
)

_MEASURE = 720
"""Widest the column of text gets, in pixels.

A line the eye can take in without moving the head. Wider than this and a
paragraph is read by sweeping across a monitor, which is the thing the centre
of the screen was cleared to avoid.
"""


class ReadingDialog(QDialog):
    """A window holding one text of the user's own, centred and scrollable."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_TITLE)
        self.setStyleSheet(STYLESHEET)
        # Not modal: the meeting behind it keeps being translated, and the text
        # stays in the window when it is closed.
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.resize(880, 720)

        hint = QLabel(_HINT)
        hint.setObjectName("caption")
        hint.setWordWrap(True)

        self._text = QPlainTextEdit()
        self._text.setPlaceholderText("Вставьте текст сюда")
        self._text.setStyleSheet(READING_TEXT_STYLE)
        # Grows to the measure and no further; what is left over goes to the
        # margins either side, which is what keeps the column in the middle
        # however wide the window is pulled.
        self._text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._text.setMaximumWidth(_MEASURE)
        self._text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(self._build_column())

    def _build_column(self) -> QHBoxLayout:
        """The text in the middle, with the same margin on either side."""
        column = QHBoxLayout()
        column.addStretch(1)
        column.addWidget(self._text, stretch=10)
        column.addStretch(1)
        return column

    @property
    def text(self) -> str:
        """What is in the window right now."""
        return self._text.toPlainText()

    def bring_to_front(self) -> None:
        """Show the window in front, with whatever was left in it."""
        self.show()
        self.raise_()
        self.activateWindow()
