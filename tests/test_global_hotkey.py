"""The key that brings the window back once the taskbar button is gone.

The press itself cannot be delivered in a test - it comes from Windows, not from
Qt - so what is checked here is everything on either side of it: the combination
is understood, the window does the right thing when it arrives, and the
interface says something useful when the combination could not be taken.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QWidget

from config import settings
from ui.global_hotkey import Combination, WindowHotkey, parse

pytestmark = pytest.mark.usefixtures("qt_app")

_MOD_NOREPEAT = 0x4000
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004

_SPARE = "Ctrl+Alt+F24"
"""Used by the tests, so they never fight the application over one key."""


class AlwaysActive(QWidget):
    """A window that reports itself in front, which offscreen ones do not."""

    def isActiveWindow(self) -> bool:  # noqa: N802 - Qt override
        return True


def hotkey(window: QWidget, shortcut: str = _SPARE) -> WindowHotkey:
    """A hotkey on a spare combination, installed if Windows allows it."""
    return WindowHotkey(window, shortcut=shortcut)


# -- reading the combination -----------------------------------------------


def test_the_default_from_settings_is_understood() -> None:
    """A shortcut nobody can parse would be a feature that never worked."""
    assert parse(settings.SHOW_WINDOW_HOTKEY).text == settings.SHOW_WINDOW_HOTKEY


def test_modifiers_and_key_become_the_numbers_windows_wants() -> None:
    combination = parse("Ctrl+Alt+A")

    assert combination == Combination(
        modifiers=_MOD_NOREPEAT | _MOD_CONTROL | _MOD_ALT, key=0x41, text="Ctrl+Alt+A"
    )


def test_holding_the_key_down_is_one_press() -> None:
    """Otherwise the window would flicker between shown and hidden."""
    assert parse("Ctrl+Alt+A").modifiers & _MOD_NOREPEAT


@pytest.mark.parametrize(
    ("shortcut", "key"),
    [("ctrl+shift+z", 0x5A), ("CTRL+ALT+7", 0x37), ("Ctrl+F5", 0x74), ("Ctrl+Alt+F24", 0x87)],
)
def test_letters_digits_and_function_keys(shortcut: str, key: int) -> None:
    assert parse(shortcut).key == key


def test_the_case_it_is_written_in_does_not_matter() -> None:
    assert parse("CONTROL+shift+q").modifiers & (_MOD_CONTROL | _MOD_SHIFT)


@pytest.mark.parametrize("shortcut", ["A", "", "Ctrl+", "Meta+A", "Ctrl+Alt+Home", "Ctrl+F25"])
def test_what_cannot_be_registered_is_refused(shortcut: str) -> None:
    """Registering something else instead would be a key that silently lies."""
    with pytest.raises(ValueError):
        parse(shortcut)


# -- what the press does ---------------------------------------------------


def test_a_minimized_window_comes_back() -> None:
    window = QWidget()
    window.show()
    window.showMinimized()
    switch = hotkey(window)

    switch.pressed.emit()

    assert not window.isMinimized()
    assert window.isVisible()
    switch.remove()
    window.close()


def test_pressing_it_again_sends_the_window_away() -> None:
    """One key for both directions is one thing to remember mid-conversation."""
    window = AlwaysActive()
    window.show()
    switch = hotkey(window)

    switch.pressed.emit()

    assert window.isMinimized()
    switch.remove()
    window.close()


# -- saying what happened --------------------------------------------------


def test_an_unusable_combination_is_reported_rather_than_registered() -> None:
    window = QWidget()

    switch = hotkey(window, shortcut="Ctrl+Alt+Home")

    assert not switch.is_installed
    assert "Alt+Tab" in switch.status(), "the way back has to be in the message"
    switch.remove()


def test_the_status_line_names_the_combination() -> None:
    window = QWidget()
    switch = hotkey(window)

    assert _SPARE in switch.status()
    switch.remove()


def test_giving_it_back_twice_is_harmless() -> None:
    """Closing a window that never registered one must not fail."""
    switch = hotkey(QWidget(), shortcut="Ctrl+Alt+Home")

    switch.remove()
    switch.remove()

    assert not switch.is_installed
