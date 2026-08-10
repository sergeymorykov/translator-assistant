"""Rehearsal.

The interviewer's questions appear where the other participant's do, so this
panel is only the switch and what came back: what the interviewer asked, and
what it heard you say.

Seeing your own answer written down is most of the value. It is recognized as
English, so it shows what you actually pronounced rather than what you meant.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_IDLE = "Начать тренировку"
_RUNNING = "Закончить"
_WAITING = "слушаю ваш ответ…"


class PracticePanel(QGroupBox):
    """Start and stop a rehearsal, and show what it heard."""

    start_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Тренировка", parent)
        self._running = False

        self._toggle = QPushButton(_IDLE)
        self._toggle.setToolTip(
            "Собеседник будет задавать вопросы по вашей справке. Отвечайте вслух "
            "по-английски — на время тренировки микрофон включается сам."
        )
        self._toggle.clicked.connect(self._on_clicked)

        self._state = QLabel("")
        self._state.setObjectName("caption")
        self._state.setWordWrap(True)

        self._heard = QLabel("")
        self._heard.setObjectName("secondaryText")
        self._heard.setWordWrap(True)

        controls = QHBoxLayout()
        controls.addWidget(self._toggle)
        controls.addWidget(self._state, stretch=1)

        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(QLabel("Вы ответили:"))
        layout.addWidget(self._heard)

    def show_question(self, question: str, index: int) -> None:
        """A question was asked; the answer panel shows the question itself."""
        self._state.setText(f"вопрос {index}: {_WAITING}")

    def show_answer(self, answer: str, confidence: float) -> None:
        """What the microphone heard, in the language being practised."""
        self._heard.setText(answer or "— ничего не разобрал —")
        self._state.setText(f"услышано ({confidence:.0%})")

    def show_running(self, running: bool, reason: str) -> None:
        """Reflect the rehearsal state without re-emitting the request."""
        self._running = running
        self._toggle.setText(_RUNNING if running else _IDLE)
        if running:
            self._state.setText("начинаем…")
        else:
            self._state.setText(reason or "")

    def clear(self) -> None:
        """Reset the panel."""
        self._heard.setText("")
        self._state.setText("")

    def _on_clicked(self) -> None:
        if self._running:
            self.stop_requested.emit()
        else:
            self.start_requested.emit()
