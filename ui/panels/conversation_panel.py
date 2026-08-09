"""Conversation log.

Shows what was said and what was suggested in reply, one view at a time. Both
are kept: after a meeting the useful record is often not the question but the
answer that was offered for it, and putting them in one list side by side makes
either hard to read.
"""

from __future__ import annotations

from uuid import UUID

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.models.conversation import ConversationTurn
from core.models.enums import Speaker

_SPEAKER_LABEL = {Speaker.REMOTE: "Собеседник", Speaker.LOCAL: "Вы"}

_SAID = "Показаны реплики"
_ANSWERED = "Показаны ответы"
_NO_ANSWER = "(ответ не предлагался)"


class ConversationPanel(QGroupBox):
    """Scrollable list of turns, or of the replies suggested for them."""

    clear_requested = Signal()
    export_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Журнал диалога", parent)
        self._turns: list[ConversationTurn] = []
        self._rows: dict[UUID, int] = {}
        self._showing_answers = False

        self._view = QPushButton(_SAID)
        self._view.setCheckable(True)
        self._view.setToolTip("Переключить между репликами собеседника и предложенными ответами.")
        self._view.toggled.connect(self._on_view_changed)

        self._list = QListWidget()
        self._list.setWordWrap(True)
        self._list.setAlternatingRowColors(True)

        self._status = QLabel("")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)

        self._build_buttons()
        header = QHBoxLayout()
        header.addWidget(self._view)
        header.addStretch(1)

        controls = QHBoxLayout()
        controls.addWidget(self._status, stretch=1)
        controls.addWidget(self._export)
        controls.addWidget(self._export_as)
        controls.addWidget(self._clear)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(self._list, stretch=1)
        layout.addLayout(controls)

    def _build_buttons(self) -> None:
        """Saving and clearing, which sit under the list rather than over it."""
        self._export = QPushButton("Сохранить")
        self._export.setToolTip("Записать диалог в файл, чтобы вернуться к нему после встречи.")
        self._export.clicked.connect(lambda: self.export_requested.emit(""))
        self._export_as = QPushButton("…")
        self._export_as.setToolTip("Сохранить в выбранное место")
        self._export_as.setFixedWidth(32)
        self._export_as.clicked.connect(self._choose_destination)
        self._clear = QPushButton("Очистить")
        self._clear.clicked.connect(self.clear_requested)

    # -- the log -----------------------------------------------------------

    def add_turn(self, turn: ConversationTurn) -> None:
        """Append one recorded turn and keep the newest visible."""
        self._rows[turn.correlation_id] = len(self._turns)
        self._turns.append(turn)
        item = QListWidgetItem(self._format(turn))
        item.setToolTip(f"уверенность распознавания: {turn.confidence:.0%}")
        self._list.addItem(item)
        self._list.scrollToBottom()

    def update_turn(self, turn: ConversationTurn) -> None:
        """Redraw a turn that gained something, currently its suggested reply."""
        row = self._rows.get(turn.correlation_id)
        if row is None:
            self.add_turn(turn)
            return
        self._turns[row] = turn
        item = self._list.item(row)
        if item is not None:
            item.setText(self._format(turn))

    def clear(self) -> None:
        """Empty the log."""
        self._turns.clear()
        self._rows.clear()
        self._list.clear()
        self._status.setText("")
        self._status.setToolTip("")

    def show_exported(self, path: str, turns: int) -> None:
        """Say where the conversation went; the file name alone is not enough."""
        self._status.setText(f"сохранено ({turns}): {path}")
        self._status.setToolTip(path)

    # -- the two views -----------------------------------------------------

    def _on_view_changed(self, showing_answers: bool) -> None:
        self._showing_answers = showing_answers
        self._view.setText(_ANSWERED if showing_answers else _SAID)
        for row, turn in enumerate(self._turns):
            item = self._list.item(row)
            if item is not None:
                item.setText(self._format(turn))

    def _format(self, turn: ConversationTurn) -> str:
        """Two lines: the turn itself, or the reply that was offered for it."""
        if self._showing_answers:
            return self._as_answer(turn)
        who = _SPEAKER_LABEL[turn.speaker]
        if not turn.is_translated:
            return f"{who}: {turn.source_text}\n(перевод недоступен)"
        return f"{who}: {turn.source_text}\n→ {turn.translated_text}"

    @staticmethod
    def _as_answer(turn: ConversationTurn) -> str:
        """What was suggested in reply, in both languages."""
        who = _SPEAKER_LABEL[turn.speaker]
        if turn.answer is None:
            return f"{who}: {turn.source_text}\n{_NO_ANSWER}"
        return f"Ответ: {turn.answer.english}\n→ {turn.answer.russian}"

    def _choose_destination(self) -> None:
        """Ask where to save. A cancelled dialog asks for nothing."""
        from PySide6.QtWidgets import QFileDialog

        from config import settings
        from services.conversation.export import default_filename

        suggested = settings.EXPORT_DIR / default_filename()
        chosen, _filter = QFileDialog.getSaveFileName(
            self, "Сохранить диалог", str(suggested), "Markdown (*.md)"
        )
        if chosen:
            self.export_requested.emit(chosen)
