"""The suggested reply.

Both languages at once, and the Russian is not decoration: the user is about to
say the English out loud, and the Russian is how they check that it says what
they mean before they do.

Nothing here reaches the meeting. The suggestion is read, judged and spoken by
the user, or ignored.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

_IDLE = "—"
_THINKING = "подбираю ответ…"


class AnswerPanel(QGroupBox):
    """What the user could say back, in English and in Russian."""

    answers_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Что ответить", parent)
        self._english = QLabel(_IDLE)
        self._english.setObjectName("primaryText")
        self._english.setWordWrap(True)
        self._english.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._english.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._russian = QLabel("")
        self._russian.setObjectName("secondaryText")
        self._russian.setWordWrap(True)

        self._state = QLabel("")
        self._state.setObjectName("caption")

        self._enabled = QCheckBox("Предлагать ответы")
        self._enabled.setChecked(True)
        self._enabled.setToolTip(
            "Подбирать ответ на вопрос собеседника. Перевод его слов работает в любом случае."
        )
        self._enabled.toggled.connect(self.answers_toggled)

        controls = QHBoxLayout()
        controls.addWidget(self._enabled)
        controls.addStretch(1)
        controls.addWidget(self._state)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Скажите это вслух (английский):"))
        layout.addWidget(self._english, stretch=1)
        layout.addWidget(self._russian)
        layout.addLayout(controls)

    def show_thinking(self, question: str) -> None:
        """A reply is being worked out for the question just asked."""
        self._state.setText(_THINKING)

    def show_answer(self, english: str, russian: str) -> None:
        """The suggestion, in the language spoken and the language checked."""
        self._english.setText(english or _IDLE)
        self._russian.setText(russian)
        self._state.setText("")

    def show_declined(self, reason: str, failed: bool) -> None:
        """Say why there is no suggestion.

        Nothing to answer is a normal outcome and must not look like a fault;
        a service that could not be reached must not look like silence.
        """
        self._state.setText(f"не удалось: {reason}" if failed else "вопроса не было")
        if failed:
            return
        self._english.setText(_IDLE)
        self._russian.setText("")

    def set_answers_enabled(self, enabled: bool) -> None:
        """Reflect the setting without re-emitting the toggle."""
        self._enabled.blockSignals(True)
        self._enabled.setChecked(enabled)
        self._enabled.blockSignals(False)
        if not enabled:
            self.clear()

    def clear(self) -> None:
        """Reset the panel for a new conversation."""
        self._english.setText(_IDLE)
        self._russian.setText("")
        self._state.setText("")
