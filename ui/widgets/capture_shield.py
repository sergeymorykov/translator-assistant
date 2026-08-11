"""The switch that keeps the assistant off a shared screen.

It holds every top-level window of the application, because a shield over the
main window only would leave the two text windows in the share - and those are
the ones holding a whole pasted text.

A switch rather than a setting baked in: the user may want to show the panel on
purpose, and a window that cannot be shown at all is a worse problem than one
that shows when it should not.

Applied again whenever a window is shown. A window that was never opened has no
native handle for Windows to mark, so the text windows are shielded the moment
they first appear rather than at start-up.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QCheckBox, QWidget

from config import settings
from ui.window_privacy import is_available, set_hidden_from_sharing

_LABEL = "Скрыть от демонстрации экрана"

_TOOLTIP = (
    "Окна остаются на вашем экране, но не попадают в демонстрацию экрана, "
    "в скриншоты и в запись, а кнопка приложения убирается с панели задач. "
    f"Свернуть и вернуть окно: {settings.SHOW_WINDOW_HOTKEY} или Alt+Tab."
)

_UNSUPPORTED = "Нужна Windows 10 версии 2004 или новее — на этой системе недоступно."

Applier = Callable[[QWidget, bool], bool]


class CaptureShield(QCheckBox):
    """Hides every window of the application from screen capture."""

    def __init__(
        self,
        windows: Sequence[QWidget],
        *,
        apply: Applier = set_hidden_from_sharing,
        available: Callable[[], bool] = is_available,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(_LABEL, parent)
        self._windows = tuple(windows)
        self._apply = apply
        if not available():
            self.setEnabled(False)
            self.setChecked(False)
            self.setToolTip(_UNSUPPORTED)
            return
        self.setToolTip(_TOOLTIP)
        self.setChecked(settings.HIDE_FROM_SCREEN_CAPTURE)
        self.toggled.connect(self._on_toggled)
        for window in self._windows:
            window.installEventFilter(self)

    @property
    def protects(self) -> tuple[QWidget, ...]:
        """The windows this switch covers."""
        return self._windows

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        """Shield a window as it appears, when the switch is on."""
        shown = event.type() is QEvent.Type.Show and self.isChecked()
        if shown and isinstance(watched, QWidget):
            self._apply(watched, True)
            QTimer.singleShot(0, self._reapply)
        return super().eventFilter(watched, event)

    def _on_toggled(self, hidden: bool) -> None:
        """Apply the decision to every window at once, shown or not."""
        for window in self._windows:
            self._apply(window, hidden)

    def _reapply(self) -> None:
        """Once more, after the window has finished appearing.

        The taskbar creates a button as the window becomes visible, which can
        happen after Qt has delivered the show event; removing a button that
        does not exist yet does nothing and it appears anyway. Applied to every
        window rather than the one that was shown, because those outlive the
        deferred call and a window that is closing might not.
        """
        if self.isChecked():
            self._on_toggled(True)
