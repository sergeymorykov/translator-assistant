"""The switches under the answer: what is offered, and the voice that reads it.

Separated from the answer itself, which is the thing read while somebody waits.
These are set once and then ignored, and keeping them here is what leaves the
panel above free to be nothing but the phrase to say.

Three rows rather than one: on a single line the switches, the tempo and the
buttons demanded 712 pixels, which made the answer - the middle column - decide
how wide the whole window has to be. Height is what that column has plenty of.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.widgets.speed_control import SpeedControl

IDLE = "готов"


class PrompterControls(QWidget):
    """Whether replies are offered, whether they are spoken, and how."""

    answers_toggled = Signal(bool)
    prompter_toggled = Signal(bool)
    speed_requested = Signal(float)
    replay_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._answers = QCheckBox("Предлагать ответы")
        self._answers.setChecked(True)
        self._answers.setToolTip(
            "Подбирать ответ на вопрос собеседника. Перевод его слов работает в любом случае."
        )
        self._answers.toggled.connect(self.answers_toggled)

        self._voice = QCheckBox("Голосовой суфлёр")
        self._voice.setChecked(True)
        self._voice.setToolTip("Произносить ответ в наушники. Собеседник этого не слышит.")
        self._voice.toggled.connect(self.prompter_toggled)

        self._speed = SpeedControl()
        self._speed.speed_changed.connect(self.speed_requested)

        self._replay = QPushButton("Повторить")
        self._replay.clicked.connect(self.replay_requested)
        self._stop = QPushButton("Стоп")
        self._stop.setToolTip("Прервать произношение. Само оно не прерывается.")
        self._stop.clicked.connect(self.stop_requested)

        self._state = QLabel(IDLE)
        self._state.setObjectName("playbackState")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(_row(self._answers, self._voice))
        layout.addLayout(_row(self._speed))
        layout.addLayout(self._build_playback())

    def _build_playback(self) -> QHBoxLayout:
        playback = QHBoxLayout()
        playback.addWidget(self._state, stretch=1)
        playback.addWidget(self._replay)
        playback.addWidget(self._stop)
        return playback

    # -- state -------------------------------------------------------------

    def show_state(self, text: str) -> None:
        """What the voice is doing right now, in one line."""
        self._state.setText(text)

    @property
    def state(self) -> str:
        """The line currently shown, so a caller can add to it."""
        return self._state.text()

    def set_answers_enabled(self, enabled: bool) -> None:
        """Reflect the setting without re-emitting the toggle."""
        self._answers.blockSignals(True)
        self._answers.setChecked(enabled)
        self._answers.blockSignals(False)

    def set_prompter_enabled(self, enabled: bool, reason: str) -> None:
        """Reflect the voice state; the English text stays on screen either way."""
        self._voice.blockSignals(True)
        self._voice.setChecked(enabled)
        self._voice.blockSignals(False)
        self._replay.setEnabled(enabled)
        self._speed.setEnabled(enabled)
        if enabled:
            self._state.setText(IDLE)
        else:
            self._state.setText(f"выключен: {reason}" if reason else "выключен")

    def set_speed(self, speed: float) -> None:
        """Show the tempo the prompter settled on, which may be clamped."""
        self._speed.set_speed(speed)


def _row(*widgets: QWidget) -> QHBoxLayout:
    """One line of controls, packed left."""
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch(1)
    return row
