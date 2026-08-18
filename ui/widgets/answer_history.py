"""Going back to an answer that has been replaced.

A suggestion stays on screen until the next one arrives, and the next one can
arrive for anything: the other participant clearing their throat, a stray remark
picked up by the microphone, the assistant hearing itself. The answer the user
was about to say then vanishes, and there is no way back to it - which is the
one moment they most need it.

So every answer that has been offered is kept, and the two arrows walk through
them. New answers keep arriving while the user reads an old one; they are added
and counted, and the position tells them there is something newer, but nothing
moves under their eyes until they ask for it.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

_BACK = "◀"
_FORWARD = "▶"
_EMPTY = "—"


class AnswerHistory(QWidget):
    """Keeps every answer offered, and shows one of them at a time."""

    shown = Signal(str, str)
    """The answer to display now, in English and in Russian."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[tuple[str, str]] = []
        self._index = -1

        self._back = QPushButton(_BACK)
        self._back.setToolTip("Предыдущий ответ")
        self._back.clicked.connect(self._on_back)
        self._forward = QPushButton(_FORWARD)
        self._forward.setToolTip("Следующий ответ")
        self._forward.clicked.connect(self._on_forward)
        for button in (self._back, self._forward):
            button.setMaximumWidth(36)

        self._position = QLabel(_EMPTY)
        self._position.setObjectName("caption")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        layout.addWidget(self._back)
        layout.addWidget(self._position)
        layout.addWidget(self._forward)
        layout.addStretch(1)
        self._refresh()

    @property
    def is_live(self) -> bool:
        """Whether the answer on screen is the most recent one.

        What is being spoken, highlighted and replayed is always the newest
        answer, so while an older one is on screen none of that may touch it.
        """
        return self._index == len(self._items) - 1

    def add(self, english: str, russian: str) -> None:
        """Keep a new answer, and show it unless an older one is being read."""
        following = self.is_live
        self._items.append((english, russian))
        if following or self._index < 0:
            self._index = len(self._items) - 1
            self._emit()
        self._refresh()

    def clear(self) -> None:
        """Forget every answer; a new conversation starts empty."""
        self._items.clear()
        self._index = -1
        self._refresh()

    # -- internals ---------------------------------------------------------

    def _on_back(self) -> None:
        if self._index > 0:
            self._index -= 1
            self._emit()

    def _on_forward(self) -> None:
        if self._index < len(self._items) - 1:
            self._index += 1
            self._emit()

    def _emit(self) -> None:
        english, russian = self._items[self._index]
        self.shown.emit(english, russian)
        self._refresh()

    def _refresh(self) -> None:
        """Say where in the history the user is, and where they can go."""
        total = len(self._items)
        self._back.setEnabled(self._index > 0)
        self._forward.setEnabled(self._index < total - 1)
        if total == 0:
            self._position.setText(_EMPTY)
            return
        newer = "" if self.is_live else " — есть новее"
        self._position.setText(f"{self._index + 1} из {total}{newer}")
