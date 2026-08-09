"""Notes about the meeting.

Written before it starts, or edited during it. The conversation log only knows
what has already been said, which at the beginning is nothing - exactly when
project names, abbreviations and terminology are most likely to come out wrong.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QGroupBox, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from config import settings

_HINT = (
    "Тема встречи, о чём вас будут спрашивать, названия проектов, "
    "термины, имена. Всё это уходит в подсказку ответа."
)

_SETTLE_MS = 600
"""Wait after the last keystroke before publishing, so typing is not chatty."""


class BriefPanel(QGroupBox):
    """A free-form note the assistant reads before suggesting a reply."""

    brief_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("О встрече", parent)
        hint = QLabel(_HINT)
        hint.setObjectName("caption")
        hint.setWordWrap(True)

        self._text = QPlainTextEdit()
        self._text.setPlaceholderText(_HINT)
        self._text.textChanged.connect(self._on_typed)

        self._counter = QLabel("")
        self._counter.setObjectName("caption")

        # Publishing on every keystroke would send a request per character; the
        # timer collapses a burst of typing into one change.
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(_SETTLE_MS)
        self._settle.timeout.connect(self._publish)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._text, stretch=1)
        layout.addWidget(self._counter)
        self._show_length()

    @property
    def brief(self) -> str:
        """What is written now."""
        return self._text.toPlainText()

    def set_brief(self, brief: str) -> None:
        """Show notes decided elsewhere, without asking for them again."""
        self._text.blockSignals(True)
        self._text.setPlainText(brief)
        self._text.blockSignals(False)
        self._show_length()

    def _on_typed(self) -> None:
        self._show_length()
        self._settle.start()

    def _publish(self) -> None:
        self.brief_changed.emit(self.brief)

    def _show_length(self) -> None:
        """Say how much will be sent, and when it stops fitting."""
        length = len(self.brief.strip())
        limit = settings.MEETING_BRIEF_MAX_CHARS
        self._counter.setText(
            f"{length} из {limit}" + (" — лишнее не отправится" if length > limit else "")
        )
