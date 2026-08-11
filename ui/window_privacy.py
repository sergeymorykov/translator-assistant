"""Keeping a window out of a screen share.

Windows can mark a window as one that capture must not see:
``SetWindowDisplayAffinity`` with ``WDA_EXCLUDEFROMCAPTURE`` leaves it on the
physical display and removes it from everything that records the screen -
Telemost's screen sharing, screenshots, recorders. It is the same mechanism a
password manager uses to keep a vault off a shared screen.

Why the assistant needs it: the user shares their screen to show a slide or an
editor, and what the other participant then also sees is a panel of subtitles of
their own speech, being retranslated back at them. That is a distraction for
them and a window the user cannot move out of the way, because they need to keep
reading it.

Nothing here decides anything: it sets a property of a window and says whether
Windows accepted it. Off Windows, and on builds older than 10 2004, the call
does not exist and the answer is a plain no rather than a pretence.
"""

from __future__ import annotations

import logging
import sys
from functools import lru_cache
from typing import Any

from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)

_WDA_NONE = 0x00000000
"""The default: the window is captured like any other."""

_WDA_EXCLUDEFROMCAPTURE = 0x00000011
"""Present on the display, absent from every capture. Windows 10 2004 and later.

``WDA_MONITOR`` is deliberately not used as a fallback. It hides the contents by
painting the window black in the capture, which is a black rectangle following
the user around a shared screen - more distracting than the window it replaces,
and the distraction is the thing being fixed.
"""


@lru_cache(maxsize=1)
def _user32() -> Any | None:
    """The Windows library that owns the call, or None where there is none."""
    if sys.platform != "win32":
        logger.info("Hiding windows from screen capture needs Windows")
        return None
    try:
        import ctypes
        from ctypes import wintypes

        library = ctypes.WinDLL("user32", use_last_error=True)
        library.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
        library.SetWindowDisplayAffinity.restype = wintypes.BOOL
    except Exception:
        logger.warning("Cannot reach SetWindowDisplayAffinity", exc_info=True)
        return None
    return library


def is_available() -> bool:
    """Whether a window can be hidden from capture at all on this machine."""
    return _user32() is not None


def set_hidden_from_capture(window: QWidget, hidden: bool) -> bool:
    """Take the window out of screen capture, or put it back.

    Returns whether Windows accepted it. A refusal is worth reporting rather
    than ignoring: the user would otherwise believe a window is hidden while
    the meeting is watching it.
    """
    library = _user32()
    if library is None:
        return False
    import ctypes

    affinity = _WDA_EXCLUDEFROMCAPTURE if hidden else _WDA_NONE
    if not library.SetWindowDisplayAffinity(int(window.winId()), affinity):
        logger.warning(
            "Windows refused to change the capture affinity of %s (error %d)",
            window.windowTitle() or type(window).__name__,
            ctypes.get_last_error(),
        )
        return False
    logger.info(
        "%s is now %s screen sharing",
        window.windowTitle() or type(window).__name__,
        "hidden from" if hidden else "visible to",
    )
    return True
