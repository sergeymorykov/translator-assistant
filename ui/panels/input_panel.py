"""Typed input panel.

Audio capture arrives in phase 2, so until then a typed phrase is how both
pipelines are exercised. It stays useful afterwards for reproducing a
conversation without a live meeting.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.models.enums import PipelineId


class InputPanel(QGroupBox):
    """Sends a typed phrase into one of the pipelines."""

    utterance_requested = Signal(object, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Ввод без микрофона", parent)
        self._field = QLineEdit()
        self._field.setPlaceholderText("Введите фразу и выберите, кто её произнёс")
        self._field.returnPressed.connect(self._send_local)

        self._local = QPushButton("Это сказал я (RU → EN)")
        self._local.clicked.connect(self._send_local)
        self._remote = QPushButton("Это сказал собеседник (EN → RU)")
        self._remote.clicked.connect(self._send_remote)

        buttons = QHBoxLayout()
        buttons.addWidget(self._local)
        buttons.addWidget(self._remote)

        layout = QVBoxLayout(self)
        layout.addWidget(self._field)
        layout.addLayout(buttons)

    def set_enabled_state(self, running: bool) -> None:
        """Only accept input while the pipelines are running."""
        self._field.setEnabled(running)
        self._local.setEnabled(running)
        self._remote.setEnabled(running)

    def _send_local(self) -> None:
        self._send(PipelineId.OUTBOUND)

    def _send_remote(self) -> None:
        self._send(PipelineId.INBOUND)

    def _send(self, pipeline: PipelineId) -> None:
        text = self._field.text().strip()
        if not text:
            return
        self._field.clear()
        self.utterance_requested.emit(pipeline, text)
