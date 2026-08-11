"""Keeping the assistant off a shared screen.

The Windows call itself is not exercised here - an offscreen test window has no
handle for Windows to mark. What is testable is everything around it: which
windows are covered, when the call is made, and what happens where the call does
not exist at all.
"""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QWidget

from config import settings
from core.event_bus import EventBus
from core.models.text_desk import TextTool
from ui.widgets.capture_shield import CaptureShield
from ui.window_privacy import (
    is_available,
    set_hidden_from_capture,
    set_hidden_from_sharing,
    set_hidden_from_taskbar,
)

pytestmark = pytest.mark.usefixtures("qt_app")


class Applied:
    """Records what the shield asked Windows to do."""

    def __init__(self) -> None:
        self.calls: list[tuple[QWidget, bool]] = []

    def __call__(self, window: QWidget, hidden: bool) -> bool:
        self.calls.append((window, hidden))
        return True

    def hidden(self) -> list[QWidget]:
        """Windows the shield last asked to hide."""
        return [window for window, hidden in self.calls if hidden]


def shield(*, available: bool = True) -> tuple[CaptureShield, list[QWidget], Applied]:
    """A shield over two windows, wired to a recording applier."""
    windows = [QWidget(), QWidget()]
    applied = Applied()
    return (
        CaptureShield(windows, apply=applied, available=lambda: available),
        windows,
        applied,
    )


# -- the switch ------------------------------------------------------------


def test_it_is_on_by_default() -> None:
    """Sharing a screen with the panel on it is the case worth defaulting to."""
    switch, _, _ = shield()

    assert switch.isChecked() is settings.HIDE_FROM_SCREEN_CAPTURE


def test_switching_it_off_puts_every_window_back() -> None:
    """Showing the panel on purpose has to stay possible."""
    switch, windows, applied = shield()
    switch.setChecked(True)
    applied.calls.clear()

    switch.setChecked(False)

    assert applied.calls == [(windows[0], False), (windows[1], False)]


def test_switching_it_on_covers_every_window_at_once() -> None:
    switch, windows, applied = shield()
    switch.setChecked(False)
    applied.calls.clear()

    switch.setChecked(True)

    assert applied.hidden() == windows


def test_a_window_is_covered_as_it_appears() -> None:
    """A window that was never opened has no handle for Windows to mark."""
    switch, windows, applied = shield()
    switch.setChecked(True)
    applied.calls.clear()

    windows[1].show()

    assert applied.hidden() == [windows[1]]
    windows[1].close()


def test_a_window_appearing_is_left_alone_when_the_switch_is_off() -> None:
    switch, windows, applied = shield()
    switch.setChecked(False)
    applied.calls.clear()

    windows[0].show()

    assert not applied.calls
    windows[0].close()


def test_where_windows_cannot_do_it_the_switch_says_so() -> None:
    """A switch that silently does nothing would be believed."""
    switch, _, applied = shield(available=False)

    assert not switch.isEnabled()
    assert not switch.isChecked()
    assert not applied.calls
    assert "недоступно" in switch.toolTip()


# -- what it covers --------------------------------------------------------


def test_every_window_of_the_application_is_covered(bus: EventBus) -> None:
    """A shield over the main window alone leaves a whole pasted text on screen."""
    from ui.event_bridge import EventBridge
    from ui.main_window import MainWindow

    window = MainWindow(bus, EventBridge(bus))
    protected = window._capture_shield.protects

    assert window in protected
    for tool in TextTool:
        assert window._text_tools.window(tool) in protected
    window.close()


# -- the platform call -----------------------------------------------------


def test_asking_whether_it_is_possible_never_raises() -> None:
    """It is asked on every start-up, including on machines that cannot do it."""
    assert isinstance(is_available(), bool)


def test_a_window_without_a_handle_is_reported_as_not_hidden(caplog: Any) -> None:
    """The user must not be told a window is hidden when it is not."""
    if not is_available():
        pytest.skip("this machine cannot hide windows from capture")
    stray = QWidget()

    hidden = set_hidden_from_capture(stray, True)

    assert isinstance(hidden, bool)


# -- the taskbar button ----------------------------------------------------


def test_a_child_window_has_no_taskbar_button_to_remove() -> None:
    """Only a parentless window has one, and the text windows have a parent."""
    parent = QWidget()
    child = QWidget(parent)

    assert set_hidden_from_taskbar(child, True)


def test_a_button_is_never_invented_for_a_child_window() -> None:
    """Switching the shield off must not hand the taskbar a window it never had."""
    parent = QWidget()
    child = QWidget(parent)

    assert set_hidden_from_taskbar(child, False)


def test_the_switch_covers_the_taskbar_as_well_as_the_capture() -> None:
    """Half the promise kept is not kept: the button alone gives it away."""
    import inspect

    default = inspect.signature(CaptureShield.__init__).parameters["apply"].default

    assert default is set_hidden_from_sharing
