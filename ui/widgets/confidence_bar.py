"""Recognition confidence indicator.

Low confidence is the user's cue that a phrase may have been misheard, so it is
shown next to the text rather than hidden in a log.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget

from config import settings


class ConfidenceBar(QWidget):
    """A small bar showing how sure recognition was."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._caption = QLabel("распознавание")
        self._caption.setObjectName("caption")
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(True)
        self._bar.setFixedHeight(14)
        self._bar.setFormat("%p%")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._caption)
        layout.addWidget(self._bar, stretch=1)
        self.set_confidence(0.0)

    def set_confidence(self, confidence: float) -> None:
        """Show a value between 0 and 1, colouring poor results."""
        percent = max(0, min(100, round(confidence * 100)))
        self._bar.setValue(percent)
        self._bar.setProperty("weak", confidence < settings.MIN_TRANSCRIPT_CONFIDENCE)
        style = self._bar.style()
        if style is not None:
            style.unpolish(self._bar)
            style.polish(self._bar)

    def clear(self) -> None:
        """Reset the indicator between utterances."""
        self.set_confidence(0.0)
