"""Working with a text, in a window over the meeting.

A separate window rather than another panel, because the two things happen at
different moments: the meeting window is watched while somebody is speaking,
this one is used when a text arrives and has to be understood before it can be
talked about. It is not modal - the meeting carries on behind it, and closing it
loses nothing.

Two columns, because the two questions a text raises are separate. The left one
answers "what does this say" and gives back a translation to be read or quoted.
The right one answers "what is this about" in English simple enough to be said
out loud to somebody who has not read it.

Like every widget here it holds no logic: it emits what was pasted and shows
what it is given.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from core.models.enums import Language
from core.models.text_desk import TextTool
from ui.theme import STYLESHEET
from ui.widgets.text_tool import TextToolColumn

_TRANSLATION_HINT = (
    "Академический перевод целиком, без пересказа и сокращений. Направление "
    "определяется по тексту: русский переводится на английский, английский — на русский."
)

_ANALYSIS_HINT = (
    "Круг вопросов текста и основные положения автора — по-английски, уровень B1. "
    "Читается вслух без запинок, и собеседник понимает с первого раза."
)

_LANGUAGE_NAMES = {Language.RU: "русский", Language.EN: "английский"}


class TextDeskDialog(QDialog):
    """The two text tools, side by side."""

    translation_requested = Signal(str)
    analysis_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Работа с текстом")
        self.setStyleSheet(STYLESHEET)
        # Not modal: the meeting behind this window keeps being translated, and
        # the user has to be able to go back to it without closing anything.
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.resize(1040, 680)

        self._translation = TextToolColumn(
            "Перевод",
            hint=_TRANSLATION_HINT,
            action="Перевести",
            source_label="Исходный текст:",
            result_label="Перевод:",
        )
        self._analysis = TextToolColumn(
            "Разбор текста",
            hint=_ANALYSIS_HINT,
            action="Разобрать",
            source_label="Текст для разбора:",
            result_label="О чём текст и что утверждает автор:",
        )
        self._translation.submitted.connect(self.translation_requested)
        self._analysis.submitted.connect(self.analysis_requested)

        layout = QVBoxLayout(self)
        layout.addLayout(self._build_columns())

    def _build_columns(self) -> QHBoxLayout:
        """Equal halves the user can drag apart."""
        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.addWidget(self._translation)
        columns.addWidget(self._analysis)
        columns.setSizes([520, 520])

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(columns)
        return layout

    # -- what came back ----------------------------------------------------

    def show_translation(self, text: str, source: Language, target: Language) -> None:
        """The translation, and which way round it was read.

        The direction is stated because nobody chose it: a passage of code with
        one Russian comment reads as English, and the user has to be able to see
        that rather than wonder why nothing changed.
        """
        self._translation.show_result(
            text, note=f"{_LANGUAGE_NAMES[source]} → {_LANGUAGE_NAMES[target]}"
        )

    def show_analysis(self, text: str) -> None:
        """What the text is about."""
        self._analysis.show_result(text)

    def show_failure(self, tool: TextTool, reason: str) -> None:
        """Put the message in the column that was waiting for an answer."""
        column = self._translation if tool is TextTool.TRANSLATION else self._analysis
        column.show_failure(reason)

    def bring_to_front(self) -> None:
        """Show the window in front, with whatever was left in it.

        Reopening keeps the texts: a translation is usually wanted next to the
        conversation that prompted it, and re-pasting it would be busywork.
        """
        self.show()
        self.raise_()
        self.activateWindow()
