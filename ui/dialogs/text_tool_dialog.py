"""One text tool, in a window of its own.

A window each rather than two columns in one, because the two are wanted at
different moments and rarely together: a message arrives and has to be
translated, or a paper has to be summed up before it can be talked about. Two
windows also means each can be put where it is useful - one over the meeting,
the other beside it - and closed without taking the other with it.

Neither is modal. The meeting behind them keeps being translated, and what was
pasted stays in the window when it is closed.

Like every widget here they hold no logic: they emit what was pasted and show
what they are given.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from core.models.enums import Language
from core.models.text_desk import TextTool
from ui.theme import STYLESHEET
from ui.widgets.text_tool import TextToolColumn

_LANGUAGE_NAMES = {Language.RU: "русский", Language.EN: "английский"}


@dataclass(frozen=True, slots=True, kw_only=True)
class _Wording:
    """Everything that differs between the two windows."""

    title: str
    hint: str
    action: str
    source_label: str
    result_label: str
    width: int
    speakable: bool = False
    """Whether the answer is something the user will say out loud."""


_WORDING = {
    TextTool.TRANSLATION: _Wording(
        title="Перевод текста",
        hint=(
            "Академический перевод целиком, без пересказа и сокращений. Направление "
            "определяется по тексту: русский переводится на английский, английский — на русский."
        ),
        action="Перевести",
        source_label="Исходный текст:",
        result_label="Перевод:",
        width=760,
    ),
    TextTool.ANALYSIS: _Wording(
        title="Разбор текста",
        hint=(
            "Связный рассказ о том, какие вопросы поднимает текст и что утверждает автор — "
            "по-английски, уровень B1. Читается вслух целиком, без запинок и без списков."
        ),
        action="Разобрать",
        source_label="Текст для разбора:",
        result_label="Что сказать о тексте вслух:",
        width=720,
        # This answer is spoken, not quoted, so the pronunciation of it is part
        # of the job. A translation is read off the screen or pasted onward.
        speakable=True,
    ),
}


class TextToolDialog(QDialog):
    """A window holding one text tool."""

    submitted = Signal(str)
    speak_requested = Signal(str)

    def __init__(self, tool: TextTool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        wording = _WORDING[tool]
        self._tool = tool
        self.setWindowTitle(wording.title)
        self.setStyleSheet(STYLESHEET)
        # Not modal: the meeting behind this window keeps being translated, and
        # the user has to be able to go back to it without closing anything.
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.resize(wording.width, 640)

        self._column = TextToolColumn(
            wording.title,
            hint=wording.hint,
            action=wording.action,
            source_label=wording.source_label,
            result_label=wording.result_label,
            speakable=wording.speakable,
        )
        self._column.submitted.connect(self.submitted)
        self._column.speak_requested.connect(self.speak_requested)

        layout = QVBoxLayout(self)
        layout.addWidget(self._column)

    @property
    def tool(self) -> TextTool:
        """Which of the two tools this window is."""
        return self._tool

    def show_result(self, text: str, *, note: str = "") -> None:
        """The answer, and anything worth saying about it."""
        self._column.show_result(text, note=note)

    def show_failure(self, reason: str) -> None:
        """Say why there is no answer, keeping what was pasted."""
        self._column.show_failure(reason)

    def bring_to_front(self) -> None:
        """Show the window in front, with whatever was left in it.

        Reopening keeps the text: a translation is usually wanted next to the
        conversation that prompted it, and re-pasting it would be busywork.
        """
        self.show()
        self.raise_()
        self.activateWindow()


def describe_direction(source: Language, target: Language) -> str:
    """Which way round a text was translated.

    Stated because nobody chose it: a passage of code with one Russian comment
    reads as English, and the user has to be able to see that rather than
    wonder why nothing changed.
    """
    return f"{_LANGUAGE_NAMES[source]} → {_LANGUAGE_NAMES[target]}"
