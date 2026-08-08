"""Panel showing what the other person said, in Russian.

This is the inbound pipeline's only output: there is no speech synthesis here.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout, QWidget

from ui.widgets.confidence_bar import ConfidenceBar


class RemotePanel(QGroupBox):
    """Russian translation of the remote participant, plus what was heard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Собеседник", parent)
        self._translation = QLabel("—")
        self._translation.setObjectName("primaryText")
        self._translation.setWordWrap(True)
        self._translation.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._translation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._heard = QLabel("")
        self._heard.setObjectName("secondaryText")
        self._heard.setWordWrap(True)

        self._confidence = ConfidenceBar()

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Перевод на русский:"))
        layout.addWidget(self._translation, stretch=1)
        layout.addWidget(QLabel("Распознано (английский):"))
        layout.addWidget(self._heard)
        layout.addWidget(self._confidence)

    def show_heard(self, text: str, confidence: float) -> None:
        """Display the recognized English speech."""
        self._heard.setText(text)
        self._confidence.set_confidence(confidence)

    def show_translation(self, text: str) -> None:
        """Display the Russian text the user reads."""
        self._translation.setText(text or "—")

    def clear(self) -> None:
        """Reset the panel for a new conversation."""
        self._translation.setText("—")
        self._heard.setText("")
        self._confidence.clear()
