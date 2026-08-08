"""Conversation log.

Shows the turns ConversationMemory recorded, so the user can look back at what
was said while the meeting continues.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import settings
from core.models.conversation import ConversationTurn
from core.models.enums import Speaker
from services.conversation.export import default_filename

_SPEAKER_LABEL = {Speaker.REMOTE: "Собеседник", Speaker.LOCAL: "Вы"}


class ConversationPanel(QGroupBox):
    """Scrollable list of conversation turns."""

    clear_requested = Signal()
    export_requested = Signal(str)
    """Where to save, or empty for the usual place under a generated name."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Журнал диалога", parent)
        self._list = QListWidget()
        self._list.setWordWrap(True)
        self._list.setAlternatingRowColors(True)

        self._status = QLabel("")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)

        self._export = QPushButton("Сохранить")
        self._export.setToolTip("Записать диалог в файл, чтобы вернуться к нему после встречи.")
        self._export.clicked.connect(lambda: self.export_requested.emit(""))
        self._export_as = QPushButton("…")
        self._export_as.setToolTip("Сохранить в выбранное место")
        self._export_as.setFixedWidth(32)
        self._export_as.clicked.connect(self._choose_destination)
        self._clear = QPushButton("Очистить")
        self._clear.clicked.connect(self.clear_requested)

        controls = QHBoxLayout()
        controls.addWidget(self._status, stretch=1)
        controls.addWidget(self._export)
        controls.addWidget(self._export_as)
        controls.addWidget(self._clear)

        layout = QVBoxLayout(self)
        layout.addWidget(self._list, stretch=1)
        layout.addLayout(controls)

    def add_turn(self, turn: ConversationTurn) -> None:
        """Append one recorded turn and keep the newest visible."""
        item = QListWidgetItem(_format_turn(turn))
        item.setToolTip(f"уверенность распознавания: {turn.confidence:.0%}")
        self._list.addItem(item)
        self._list.scrollToBottom()

    def _choose_destination(self) -> None:
        """Ask where to save. A cancelled dialog asks for nothing.

        Kept behind its own button: a modal dialog in the middle of a meeting is
        exactly what the plain button exists to avoid.
        """
        suggested = settings.EXPORT_DIR / default_filename()
        chosen, _filter = QFileDialog.getSaveFileName(
            self, "Сохранить диалог", str(suggested), "Markdown (*.md)"
        )
        if chosen:
            self.export_requested.emit(chosen)

    def show_exported(self, path: str, turns: int) -> None:
        """Say where the conversation went; the file name alone is not enough."""
        self._status.setText(f"сохранено ({turns}): {path}")
        self._status.setToolTip(path)

    def clear(self) -> None:
        """Empty the log."""
        self._list.clear()
        self._status.setText("")
        self._status.setToolTip("")


def _format_turn(turn: ConversationTurn) -> str:
    """Two lines: what was said and what it means."""
    who = _SPEAKER_LABEL[turn.speaker]
    if not turn.is_translated:
        return f"{who}: {turn.source_text}\n(перевод недоступен)"
    return f"{who}: {turn.source_text}\n→ {turn.translated_text}"
