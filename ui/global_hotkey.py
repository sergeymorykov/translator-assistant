"""A key combination that reaches the application from anywhere.

Once the taskbar button is gone, a minimized assistant is reached through
Alt+Tab - which works, and which puts the whole task switcher on a shared
screen for as long as it is held. A registered hotkey does the same job with
nothing appearing on the screen at all: Windows delivers the press straight to
this process, and no other program ever sees it.

``RegisterHotKey`` with no window registers against the thread, so the press
arrives as a message in the queue rather than at a window. That is why this is a
native event filter on the application and not an override on a widget: it works
before the window has a handle and would keep working if Qt ever rebuilt it.

The same key sends the window away again. One key that means "the assistant,
please" and "not now" is easier to remember mid-conversation than two.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QWidget

from config import settings
from ui.win32 import user32

logger = logging.getLogger(__name__)

_WM_HOTKEY = 0x0312

_HOTKEY_ID = 1
"""This application registers exactly one, so the identifier is a constant."""

_MOD_NOREPEAT = 0x4000
"""Held down is one press, not a stream of them."""

_MODIFIERS = {
    "ALT": 0x0001,
    "CTRL": 0x0002,
    "CONTROL": 0x0002,
    "SHIFT": 0x0004,
    "WIN": 0x0008,
}

_VK_F1 = 0x70

_TAKEN = "занята другой программой"
_UNSUPPORTED = "горячая клавиша доступна только в Windows"

NativeEventType = QByteArray | bytes | bytearray | memoryview
"""What Qt hands a native event filter as the kind of message. Matched exactly:
narrowing it would break the override, and every shape is a buffer of bytes."""


@dataclass(frozen=True, slots=True)
class Combination:
    """A parsed key combination, in the numbers Windows wants."""

    modifiers: int
    key: int
    text: str


def parse(shortcut: str) -> Combination:
    """Turn "Ctrl+Alt+A" into the numbers ``RegisterHotKey`` takes.

    Raises ``ValueError`` on anything it cannot register, rather than
    registering something else: a hotkey that turns out to be a different key
    is worse than one that is reported as broken at start-up.
    """
    parts = [part.strip() for part in shortcut.split("+") if part.strip()]
    if len(parts) < 2:
        raise ValueError(f"{shortcut!r} needs at least one modifier and one key")
    *names, key = parts
    modifiers = _MOD_NOREPEAT
    for name in names:
        code = _MODIFIERS.get(name.upper())
        if code is None:
            raise ValueError(f"{name!r} is not a modifier")
        modifiers |= code
    return Combination(modifiers=modifiers, key=_virtual_key(key), text="+".join(parts))


def _virtual_key(key: str) -> int:
    """The Windows code of the key itself: a letter, a digit, or F1 to F24."""
    upper = key.upper()
    if len(upper) == 1 and upper.isascii() and upper.isalnum():
        return ord(upper)
    if upper.startswith("F") and upper[1:].isdigit() and 1 <= int(upper[1:]) <= 24:
        return _VK_F1 + int(upper[1:]) - 1
    raise ValueError(f"{key!r} is not a key that can be registered")


class _HotkeyMessages(QAbstractNativeEventFilter):
    """Watches the message queue for the press and calls back.

    Kept apart from the object that owns it rather than mixed into it. Measured
    here: a filter inheriting both ``QObject`` and ``QAbstractNativeEventFilter``
    is never called by PySide6 - it received no messages at all where a plain
    one received every message the application got, hotkey included.
    """

    def __init__(self, on_pressed: Callable[[], None]) -> None:
        super().__init__()
        self._on_pressed = on_pressed

    def nativeEventFilter(  # noqa: N802 - Qt override
        self, eventType: NativeEventType, message: int  # noqa: N803 - Qt signature
    ) -> tuple[bool, int]:
        """Everything the application receives passes through; ours is acted on."""
        if _is_hotkey(eventType, message):
            self._on_pressed()
        return False, 0


class WindowHotkey(QObject):
    """Brings one window back from anywhere, and sends it away again."""

    pressed = Signal()
    """The combination was pressed, wherever the user was at the time."""

    def __init__(
        self, window: QWidget, *, shortcut: str = settings.SHOW_WINDOW_HOTKEY
    ) -> None:
        super().__init__(window)
        self._window = window
        self._installed = False
        self._combination: Combination | None = None
        self._failure = ""
        try:
            self._combination = parse(shortcut)
        except ValueError as error:
            self._failure = str(error)
            logger.warning("Cannot use %r as a hotkey: %s", shortcut, error)
        self._messages = _HotkeyMessages(self.pressed.emit)
        self.pressed.connect(self._toggle)
        self.install()

    @property
    def is_installed(self) -> bool:
        """Whether Windows is actually watching for the combination."""
        return self._installed

    @property
    def shortcut(self) -> str:
        """The combination as the user should press it."""
        return self._combination.text if self._combination else settings.SHOW_WINDOW_HOTKEY

    def status(self) -> str:
        """One line for the status bar: how to get the window back, or why not."""
        if self._installed:
            return f"Свернуть и вернуть окно: {self.shortcut} (или Alt+Tab)"
        reason = self._failure or _UNSUPPORTED
        return f"{self.shortcut}: {reason}. Окно возвращается через Alt+Tab"

    def install(self) -> bool:
        """Ask Windows to hand this combination to us wherever it is pressed."""
        combination = self._combination
        if self._installed or combination is None or sys.platform != "win32":
            return False
        library = _hotkey_api()
        application = QApplication.instance()
        if library is None or application is None:
            self._failure = _UNSUPPORTED
            return False
        if not library.RegisterHotKey(None, _HOTKEY_ID, combination.modifiers, combination.key):
            self._failure = _TAKEN
            logger.warning("%s is already registered by another program", combination.text)
            return False
        application.installNativeEventFilter(self._messages)
        self._installed = True
        logger.info("%s now brings the window back", combination.text)
        return True

    def remove(self) -> None:
        """Give the combination back, so other programs can have it again."""
        if not self._installed:
            return
        self._installed = False
        library = _hotkey_api()
        if library is not None:
            library.UnregisterHotKey(None, _HOTKEY_ID)
        application = QApplication.instance()
        if application is not None:
            application.removeNativeEventFilter(self._messages)

    def _toggle(self) -> None:
        """Bring the window forward, or put it away when it is already there."""
        window = self._window
        if window.isVisible() and window.isActiveWindow() and not window.isMinimized():
            window.showMinimized()
            return
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()


def _hotkey_api() -> Any | None:
    """user32 with the two hotkey calls declared."""
    library = user32()
    if library is None:
        return None
    try:
        from ctypes import wintypes

        library.RegisterHotKey.argtypes = (
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        )
        library.RegisterHotKey.restype = wintypes.BOOL
        library.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
        library.UnregisterHotKey.restype = wintypes.BOOL
    except Exception:
        logger.warning("Cannot reach RegisterHotKey", exc_info=True)
        return None
    return library


def _is_hotkey(event_type: NativeEventType, message: int) -> bool:
    """Whether this native message is our combination being pressed.

    Every message the application receives passes through here, so it stays
    cheap and never raises: an unreadable message is not our hotkey.
    """
    kind = event_type.data() if isinstance(event_type, QByteArray) else bytes(event_type)
    if kind != b"windows_generic_MSG":
        return False
    try:
        from ctypes import wintypes

        return bool(wintypes.MSG.from_address(int(message)).message == _WM_HOTKEY)
    except Exception:
        logger.debug("Unreadable native message", exc_info=True)
        return False
