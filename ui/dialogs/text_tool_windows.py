"""The two text windows and the buttons that open them.

One object rather than two windows, two buttons and three routing methods
scattered through the main window: the feature is a pair, it is opened as a
pair, and an answer has to reach whichever half asked for it.

The windows are built with the main window rather than on the first click. They
are wired to the bus bridge once, so an answer that arrives while a window is
closed is already in it when it is opened again.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from core.models.enums import Language
from core.models.text_desk import TextTool
from ui.dialogs.text_tool_dialog import TextToolDialog, describe_direction


class TextToolWindows(QObject):
    """Owns a window per text tool and routes what comes back to it."""

    translation_requested = Signal(str)
    analysis_requested = Signal(str)
    speak_requested = Signal(str)
    """A word of an answer the user pointed at, and therefore asked to hear."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._windows = {tool: TextToolDialog(tool, parent) for tool in TextTool}
        self._windows[TextTool.TRANSLATION].submitted.connect(self.translation_requested)
        self._windows[TextTool.ANALYSIS].submitted.connect(self.analysis_requested)
        for window in self._windows.values():
            window.speak_requested.connect(self.speak_requested)

    def window(self, tool: TextTool) -> TextToolDialog:
        """The window of one tool."""
        return self._windows[tool]

    def windows(self) -> tuple[TextToolDialog, ...]:
        """Both windows, for whatever has to treat them as windows.

        The screen-capture shield is one such thing: a shield over the main
        window alone would leave a whole pasted text on the shared screen.
        """
        return tuple(self._windows.values())

    def buttons(self) -> list[QPushButton]:
        """One button per tool, each opening its own window.

        Separate buttons rather than one: the two jobs are wanted at different
        moments, and a window that only does the thing that was asked for needs
        no reading before it can be used.
        """
        buttons = []
        for window in self._windows.values():
            button = QPushButton(window.windowTitle())
            button.setToolTip(f"{window.windowTitle()} — отдельное окно поверх этого")
            button.clicked.connect(window.bring_to_front)
            buttons.append(button)
        return buttons

    # -- what came back ----------------------------------------------------

    def show_translation(self, text: str, source: Language, target: Language) -> None:
        """The translation, and which way round it was read."""
        self._windows[TextTool.TRANSLATION].show_result(
            text, note=describe_direction(source, target)
        )

    def show_analysis(self, text: str) -> None:
        """What the text is about, as one piece to be read out loud."""
        self._windows[TextTool.ANALYSIS].show_result(text)

    def show_failure(self, tool: TextTool, reason: str) -> None:
        """Put the message in the window that was waiting for an answer."""
        self._windows[tool].show_failure(reason)
