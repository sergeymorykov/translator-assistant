"""What to say back.

One panel, because there was only ever one English sentence: the suggested reply
and the phrase the prompter speaks are the same text, and showing it twice made
the second copy look like a different answer.

Both languages are here. The English is what the user says; the Russian is how
they check that it says what they mean before saying it. It is centred in the
panel, and the panel holds the middle column of the window, so what is read out
loud while somebody waits sits where the eyes already are.

Answers are kept rather than replaced. The next one can arrive for anything - a
stray remark, the microphone catching something - and the answer the user was
about to say would otherwise be gone.

Nothing here reaches the meeting.
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGroupBox,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.theme import SPOKEN_WORD_STYLE
from ui.widgets.answer_history import AnswerHistory
from ui.widgets.prompter_controls import IDLE, PrompterControls

_EMPTY = "—"
_THINKING = "подбираю ответ…"


class AnswerPanel(QGroupBox):
    """The English to say, the Russian to check it against, and the voice."""

    answers_toggled = Signal(bool)
    prompter_toggled = Signal(bool)
    speed_requested = Signal(float)
    replay_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Что ответить", parent)
        self._phrase = ""
        """The plain text on screen, kept so a word can be marked inside it."""

        self._english = QLabel(_EMPTY)
        self._english.setObjectName("primaryText")
        # Stated rather than guessed. Qt decides between markup and plain text
        # by looking for tags, so an escaped phrase with no word highlighted in
        # it - which is what is on screen once the prompter stops - was shown
        # with its entities intact: "I&#x27;m" instead of "I'm".
        self._english.setTextFormat(Qt.TextFormat.RichText)
        self._english.setWordWrap(True)
        # Centred, because this is the one thing on screen that is read while
        # somebody waits: the panel holds the middle column, so a phrase
        # centred inside it sits where the eyes already are.
        self._english.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._english.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._russian = QLabel("")
        self._russian.setObjectName("secondaryText")
        self._russian.setWordWrap(True)
        self._russian.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._history = AnswerHistory()
        self._history.shown.connect(self._display)
        self._controls = PrompterControls()
        self._forward_controls()

        layout = QVBoxLayout(self)
        layout.addWidget(self._build_answer(), stretch=1)
        layout.addWidget(self._history)
        layout.addWidget(self._controls)

    def _build_answer(self) -> QScrollArea:
        """Both languages inside one scrolling area, centred in it.

        A suggested reply runs to two or three sentences and the panel is not
        tall enough for all of them, so the end was simply cut off - the part
        the user had not said yet. Scrolling keeps the whole answer reachable
        without shrinking the text that is meant to be read at a glance.

        The stretch above and below is what centres a short answer vertically.
        It costs nothing when the answer is long: the stretches collapse and
        the area scrolls exactly as before.
        """
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        # Short captions: which language each line is in is obvious from the
        # line itself, and a caption wide enough to spell it out set the
        # minimum width of the middle column, and with it of the window.
        layout.addWidget(_caption("Скажите вслух:"))
        layout.addWidget(self._english)
        layout.addWidget(_caption("Проверьте смысл:"))
        layout.addWidget(self._russian)
        layout.addStretch(1)

        self._scroll = QScrollArea()
        self._scroll.setWidget(inner)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return self._scroll

    def _forward_controls(self) -> None:
        """The switches belong to the panel's users, not to the panel."""
        self._controls.answers_toggled.connect(self.answers_toggled)
        self._controls.prompter_toggled.connect(self.prompter_toggled)
        self._controls.speed_requested.connect(self.speed_requested)
        self._controls.replay_requested.connect(self.replay_requested)
        self._controls.stop_requested.connect(self.stop_requested)

    # -- the answer --------------------------------------------------------

    def show_thinking(self, question: str) -> None:
        """A reply is being worked out for the question just asked."""
        self._controls.show_state(_THINKING)

    def show_answer(self, english: str, russian: str) -> None:
        """The suggestion, in the language spoken and the language checked."""
        self._history.add(english, russian)
        self._controls.show_state(IDLE)

    def show_declined(self, reason: str, failed: bool) -> None:
        """Say why there is no suggestion.

        Nothing to answer is a normal outcome and must not look like a fault; a
        service that could not be reached must not look like silence. A failure
        leaves the previous answer up, because losing it would punish the user
        for a network blip.
        """
        self._controls.show_state(f"не удалось: {reason}" if failed else "вопроса не было")
        if not failed and self._history.is_live:
            self._display("", "")

    def show_heard(self, text: str, confidence: float) -> None:
        """What the user said themselves, when the microphone is listening.

        It goes on the Russian line for the same reason the checking translation
        does: whatever is written there is the Russian of the English above it.
        """
        self._russian.setText(text)

    def show_prompt(self, text: str) -> None:
        """A phrase the user said themselves, translated into English."""
        self._history.add(text, "")

    def show_streaming_prompt(self, text: str) -> None:
        """The same, while the translator is still writing it.

        Not kept: it is the same phrase arriving, not another answer, and the
        finished one is added when it is whole.
        """
        if self._history.is_live:
            self._render(f"{text}…" if text else "")

    # -- the voice ---------------------------------------------------------

    def show_playing(self, text: str) -> None:
        """The phrase is being pronounced right now."""
        if self._history.is_live:
            self._render(text)
        self._controls.show_state("звучит…")

    def highlight_word(self, start: int, end: int) -> None:
        """Mark the word being pronounced, so the user can read along."""
        if self._history.is_live:
            self._render(self._phrase, highlight=(start, end))

    def show_finished(self, played_ms: float) -> None:
        """Playback ended normally."""
        if self._history.is_live:
            self._render(self._phrase)
        self._controls.show_state(f"{IDLE} ({played_ms / 1000:.1f} с)")

    def show_cancelled(self, reason: str, played_ms: float) -> None:
        """Playback was stopped; with barge-in off that means the user did it."""
        if self._history.is_live:
            self._render(self._phrase)
        wording = "прервано собеседником" if reason == "barge_in" else "остановлено"
        self._controls.show_state(f"{wording}, {played_ms / 1000:.1f} с")

    # -- settings ----------------------------------------------------------

    def set_answers_enabled(self, enabled: bool) -> None:
        """Reflect the setting without re-emitting the toggle."""
        self._controls.set_answers_enabled(enabled)

    def set_prompter_enabled(self, enabled: bool, reason: str) -> None:
        """Reflect the voice state without losing the text on screen."""
        self._controls.set_prompter_enabled(enabled, reason)

    def set_speed(self, speed: float) -> None:
        """Show the tempo the prompter settled on, which may be clamped."""
        self._controls.set_speed(speed)

    def clear(self) -> None:
        """Reset the panel for a new conversation."""
        self._history.clear()
        self._display("", "")
        self._controls.show_state(IDLE)

    # -- rendering ---------------------------------------------------------

    def _display(self, english: str, russian: str) -> None:
        """Put one answer on screen, from wherever in the history it came."""
        self._render(english)
        self._russian.setText(russian)
        # A different answer starts at its beginning, not where the last one
        # was being read.
        self._scroll.verticalScrollBar().setValue(0)

    def _render(self, phrase: str, *, highlight: tuple[int, int] | None = None) -> None:
        """Draw the phrase, optionally with one word marked.

        The label is given rich text, so the phrase is escaped: it is model
        output and may contain characters that would otherwise be markup.
        """
        self._phrase = phrase
        if not phrase:
            self._english.setText(_EMPTY)
            return
        if highlight is None or not 0 <= highlight[0] < highlight[1] <= len(phrase):
            self._english.setText(_escaped(phrase))
            return
        start, end = highlight
        self._english.setText(
            f"{_escaped(phrase[:start])}"
            f'<span style="{SPOKEN_WORD_STYLE}">{_escaped(phrase[start:end])}</span>'
            f"{_escaped(phrase[end:])}"
        )


def _caption(text: str) -> QLabel:
    """A line naming what is under it, centred over the text it names."""
    label = QLabel(text)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def _escaped(text: str) -> str:
    """Text safe to put inside markup.

    Quotes are left alone: nothing here goes into an attribute, and escaping
    them turns every apostrophe in a spoken English sentence into "&#x27;".
    """
    return escape(text, quote=False)
