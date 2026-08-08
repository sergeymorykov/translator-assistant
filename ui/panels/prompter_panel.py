"""Voice prompter panel.

Shows the English phrase for the user to say out loud and controls the voice
that pronounces it. The voice is heard in the headphones only; nothing here
sends audio to the meeting.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.confidence_bar import ConfidenceBar
from ui.widgets.speed_control import SpeedControl

_IDLE = "готов"


class PrompterPanel(QGroupBox):
    """English prompt, its playback state and the prompter controls."""

    replay_requested = Signal()
    stop_requested = Signal()
    prompter_toggled = Signal(bool)
    speed_requested = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Подсказка для вас", parent)
        self._prompt = QLabel("—")
        self._prompt.setObjectName("primaryText")
        self._prompt.setWordWrap(True)
        self._prompt.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._prompt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._heard = QLabel("")
        self._heard.setObjectName("secondaryText")
        self._heard.setWordWrap(True)
        self._confidence = ConfidenceBar()

        self._playback = QLabel(_IDLE)
        self._playback.setObjectName("playbackState")

        self._enabled = QCheckBox("Голосовой суфлёр")
        self._enabled.setChecked(True)
        self._enabled.setToolTip("Произносить подсказку в наушники. Собеседник этого не слышит.")
        self._enabled.toggled.connect(self.prompter_toggled)

        self._speed = SpeedControl()
        self._speed.speed_changed.connect(self.speed_requested)

        self._replay = QPushButton("Повторить")
        self._replay.clicked.connect(self.replay_requested)
        self._stop = QPushButton("Стоп")
        self._stop.clicked.connect(self.stop_requested)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Скажите это вслух (английский):"))
        layout.addWidget(self._prompt, stretch=1)
        layout.addWidget(QLabel("Распознано (русский):"))
        layout.addWidget(self._heard)
        layout.addWidget(self._confidence)
        layout.addLayout(self._build_controls())

    def _build_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        controls.addWidget(self._enabled)
        controls.addWidget(self._speed)
        controls.addStretch(1)
        controls.addWidget(self._playback)
        controls.addWidget(self._replay)
        controls.addWidget(self._stop)
        return controls

    # -- display -----------------------------------------------------------

    def show_heard(self, text: str, confidence: float) -> None:
        """Display the recognized Russian speech of the user."""
        self._heard.setText(text)
        self._confidence.set_confidence(confidence)

    def show_prompt(self, text: str) -> None:
        """Display the finished English phrase."""
        self._prompt.setText(text or "—")

    def show_streaming_prompt(self, text: str) -> None:
        """Display the phrase while the translator is still writing it."""
        self._prompt.setText(f"{text}…" if text else "—")

    def show_playing(self, text: str) -> None:
        """The prompt is being pronounced right now."""
        self._prompt.setText(text)
        self._playback.setText("звучит…")

    def show_finished(self, played_ms: float) -> None:
        """Playback ended normally."""
        self._playback.setText(f"{_IDLE} ({played_ms / 1000:.1f} с)")

    def show_cancelled(self, reason: str, played_ms: float) -> None:
        """Playback was interrupted; barge-in is the usual reason."""
        wording = "прервано собеседником" if reason == "barge_in" else f"остановлено ({reason})"
        self._playback.setText(f"{wording}, {played_ms / 1000:.1f} с")

    def set_speed(self, speed: float) -> None:
        """Show the tempo the prompter settled on, which may be clamped."""
        self._speed.set_speed(speed)

    def set_prompter_enabled(self, enabled: bool, reason: str) -> None:
        """Reflect the prompter state without re-emitting the toggle signal."""
        self._enabled.blockSignals(True)
        self._enabled.setChecked(enabled)
        self._enabled.blockSignals(False)
        self._replay.setEnabled(enabled)
        self._speed.setEnabled(enabled)
        if not enabled and reason:
            self._playback.setText(f"выключен: {reason}")
        elif not enabled:
            self._playback.setText("выключен")
        else:
            self._playback.setText(_IDLE)

    def clear(self) -> None:
        """Reset the panel for a new conversation."""
        self._prompt.setText("—")
        self._heard.setText("")
        self._confidence.clear()
        self._playback.setText(_IDLE)
