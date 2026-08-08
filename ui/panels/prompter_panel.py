"""Voice prompter panel.

Shows the English phrase for the user to say out loud and controls the voice
that pronounces it. The voice is heard in the headphones only; nothing here
sends audio to the meeting.
"""

from __future__ import annotations

from html import escape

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

from ui.theme import SPOKEN_WORD_STYLE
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
        self._phrase = ""
        """The plain text on screen, kept so a word can be marked inside it."""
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
        self._render(text)

    def show_streaming_prompt(self, text: str) -> None:
        """Display the phrase while the translator is still writing it."""
        self._render(f"{text}…" if text else "")

    def show_playing(self, text: str) -> None:
        """The prompt is being pronounced right now."""
        self._render(text)
        self._playback.setText("звучит…")

    def highlight_word(self, start: int, end: int) -> None:
        """Mark the word being pronounced, so the user can read along."""
        self._render(self._phrase, highlight=(start, end))

    def show_finished(self, played_ms: float) -> None:
        """Playback ended normally."""
        self._render(self._phrase)
        self._playback.setText(f"{_IDLE} ({played_ms / 1000:.1f} с)")

    def show_cancelled(self, reason: str, played_ms: float) -> None:
        """Playback was interrupted; barge-in is the usual reason."""
        self._render(self._phrase)
        wording = "прервано собеседником" if reason == "barge_in" else f"остановлено ({reason})"
        self._playback.setText(f"{wording}, {played_ms / 1000:.1f} с")

    def _render(self, phrase: str, *, highlight: tuple[int, int] | None = None) -> None:
        """Draw the phrase, optionally with one word marked.

        The label is given rich text, so the phrase is escaped: a translation is
        model output and may contain characters that would otherwise be markup.
        """
        self._phrase = phrase
        if not phrase:
            self._prompt.setText("—")
            return
        if highlight is None or not 0 <= highlight[0] < highlight[1] <= len(phrase):
            self._prompt.setText(escape(phrase))
            return
        start, end = highlight
        self._prompt.setText(
            f"{escape(phrase[:start])}"
            f'<span style="{SPOKEN_WORD_STYLE}">{escape(phrase[start:end])}</span>'
            f"{escape(phrase[end:])}"
        )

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
        self._render("")
        self._heard.setText("")
        self._confidence.clear()
        self._playback.setText(_IDLE)
