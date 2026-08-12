"""One column of the text desk: paste above, read below.

Both tools have the same shape - a text goes in, a text comes back, and in
between there is a wait long enough that the field has to say something. The
column is therefore one widget used twice rather than two nearly identical ones.

It knows nothing about what happens to the text: it emits what was pasted and
shows what it is given.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import settings
from ui.widgets.word_hover import WordHover

_WORKING = "работаю…"
_RUN_SHORTCUT = "Ctrl+Return"
_LISTEN = "Произносить слово под курсором"


class TextToolColumn(QGroupBox):
    """A field to paste into, a button, and the field the answer arrives in."""

    submitted = Signal(str)
    speak_requested = Signal(str)
    """One word of the answer, pointed at and therefore asked about."""

    def __init__(
        self,
        title: str,
        *,
        hint: str,
        action: str,
        source_label: str,
        result_label: str,
        speakable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        self._working = False
        """While it is, the state line says so rather than counting characters."""

        self._hover: WordHover | None = None
        self._listen: QCheckBox | None = None
        """Present only where hearing the answer is part of the job."""

        caption = QLabel(hint)
        caption.setObjectName("caption")
        caption.setWordWrap(True)

        self._source = QPlainTextEdit()
        self._source.setPlaceholderText("Вставьте текст сюда")
        self._source.textChanged.connect(self._show_length)

        self._result = QPlainTextEdit()
        self._result.setReadOnly(True)
        self._result.setPlaceholderText("Здесь появится результат")

        self._run = QPushButton(action)
        self._run.setShortcut(_RUN_SHORTCUT)
        self._run.setToolTip(f"{action} ({_RUN_SHORTCUT})")
        self._run.clicked.connect(self._on_run)

        self._state = QLabel("")
        self._state.setObjectName("caption")
        self._state.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(caption)
        layout.addWidget(QLabel(source_label))
        layout.addWidget(self._source, stretch=2)
        layout.addLayout(self._build_controls())
        layout.addWidget(QLabel(result_label))
        layout.addWidget(self._result, stretch=3)
        if speakable:
            layout.addLayout(self._build_voice())
        self._show_length()

    def _build_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        controls.addWidget(self._run)
        controls.addWidget(self._state, stretch=1)
        return controls

    def _build_voice(self) -> QHBoxLayout:
        """Hearing a word of the answer, for a column meant to be said out loud.

        A word rather than the whole text: the user can read the paragraph, and
        what they cannot do is say one particular word in it. Pointing at that
        word is the smallest way to ask, and asking again costs nothing.
        """
        self._hover = WordHover(self._result, parent=self)
        self._hover.word_hovered.connect(self._on_word_hovered)

        self._listen = QCheckBox(_LISTEN)
        self._listen.setToolTip(
            "Наведите курсор на слово в результате, и оно прозвучит в наушниках. "
            "Собеседник этого не слышит."
        )
        self._listen.setChecked(True)
        self._listen.toggled.connect(self._hover.set_enabled)
        self._hover.set_enabled(True)

        voice = QHBoxLayout()
        voice.addWidget(self._listen)
        voice.addStretch(1)
        return voice

    def _on_word_hovered(self, word: str) -> None:
        """Say which word is being pronounced, and ask for it."""
        self._state.setText(f"произношу: {word}")
        self.speak_requested.emit(word)

    # -- what the user typed -----------------------------------------------

    @property
    def source_text(self) -> str:
        """What is in the upper field right now."""
        return self._source.toPlainText()

    @property
    def result_text(self) -> str:
        """What is in the lower field right now."""
        return self._result.toPlainText()

    # -- what came back ----------------------------------------------------

    def show_result(self, text: str, *, note: str = "") -> None:
        """The answer, and the field is free again.

        ``note`` replaces the character count when there is something to say
        about the answer itself, such as which way it was translated.
        """
        self._result.setPlainText(text)
        self._finish()
        self._show_length()
        if note:
            self._state.setText(note)

    def show_failure(self, reason: str) -> None:
        """Say why there is no answer, keeping the text that was pasted.

        The previous result is left alone: losing a translation to a network
        blip would punish the user for something they did not do.
        """
        self._finish()
        self._state.setText(f"не удалось: {reason}")

    def clear(self) -> None:
        """Empty both fields."""
        self._source.clear()
        self._result.clear()
        self._finish()
        self._show_length()

    # -- internals ---------------------------------------------------------

    def _on_run(self) -> None:
        """Ask for the work, unless there is nothing to work on."""
        text = self.source_text.strip()
        if not text:
            self._state.setText("сначала вставьте текст")
            return
        self._working = True
        self._run.setEnabled(False)
        self._state.setText(_WORKING)
        self.submitted.emit(text)

    def _finish(self) -> None:
        """The wait is over, however it ended."""
        self._working = False
        self._run.setEnabled(True)

    def _show_length(self) -> None:
        """Say how much will be sent, and when it stops fitting.

        Silent while the endpoint is working: the wait is what the user needs to
        see there, and editing the text meanwhile must not hide it.
        """
        if self._working:
            return
        length = len(self.source_text.strip())
        limit = settings.TEXT_DESK_MAX_CHARS
        self._state.setText(
            f"{length} из {limit}" + (" — лишнее не отправится" if length > limit else "")
        )
