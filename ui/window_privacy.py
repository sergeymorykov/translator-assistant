"""Keeping a window out of a screen share.

Two things give the application away on a shared screen, and they are hidden by
two unrelated mechanisms.

The window itself: ``SetWindowDisplayAffinity`` with ``WDA_EXCLUDEFROMCAPTURE``
leaves it on the physical display and removes it from everything that records
the screen - Telemost's screen sharing, screenshots, recorders. It is the same
mechanism a password manager uses to keep a vault off a shared screen.

Its button on the taskbar, which the display affinity of a window says nothing
about: the taskbar is a window of its own and is captured as part of the desktop
with the button on it. ``ITaskbarList::DeleteTab`` removes the button. It is
used rather than the ``WS_EX_TOOLWINDOW`` style, which also removes the button
but rebuilds the frame without the minimize and maximize buttons and drops the
window out of Alt+Tab - three changes where one was wanted.

Why the assistant needs any of this: the user shares their screen to show a
slide or an editor, and what the other participant then also sees is a panel of
subtitles of their own speech, being retranslated back at them. That is a
distraction for them and a window the user cannot move out of the way, because
they need to keep reading it.

Nothing here decides anything: it sets properties of a window and says whether
Windows accepted them. Off Windows the calls do not exist and the answer is a
plain no rather than a pretence.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache, partial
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


_S_OK = 0

_CO_E_NOTINITIALIZED = -2147221008
"""COM has not been started on this thread. Qt normally has, so this is a retry."""

_CLSCTX_INPROC_SERVER = 1

_TASKBAR_LIST_CLSID = "{56FDF344-FD6D-11D0-958A-006097C9A090}"

_TASKBAR_LIST_IID = "{56FDF342-FD6D-11D0-958A-006097C9A090}"

_VTABLE_HR_INIT = 3
_VTABLE_ADD_TAB = 4
_VTABLE_DELETE_TAB = 5
"""Slots of ITaskbarList after the three IUnknown ones."""

TaskbarCall = Callable[[int], int]


@dataclass(frozen=True, slots=True)
class _TaskbarList:
    """The two calls of ITaskbarList worth having, already bound to it."""

    add: TaskbarCall
    delete: TaskbarCall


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


@lru_cache(maxsize=1)
def _taskbar_list() -> _TaskbarList | None:
    """The taskbar's list of buttons, or None where it cannot be reached.

    Kept for the life of the process rather than released after each call: it
    is asked to remove a button every time a window is shown, and Windows
    reclaims it when the process ends anyway.
    """
    if sys.platform != "win32":
        return None
    try:
        return _create_taskbar_list()
    except Exception:
        logger.warning("The taskbar button cannot be removed", exc_info=True)
        return None


def _create_taskbar_list() -> _TaskbarList:
    """Build the COM object and bind the two calls to it."""
    import ctypes
    from ctypes import wintypes

    ole32 = ctypes.WinDLL("ole32")
    ole32.CLSIDFromString.argtypes = (ctypes.c_wchar_p, ctypes.c_void_p)
    identity = _guid_type()
    clsid, iid = identity(), identity()
    ole32.CLSIDFromString(_TASKBAR_LIST_CLSID, ctypes.byref(clsid))
    ole32.CLSIDFromString(_TASKBAR_LIST_IID, ctypes.byref(iid))

    handle = ctypes.c_void_p()
    created = _co_create(ole32, clsid, iid, handle)
    if created == _CO_E_NOTINITIALIZED:
        ole32.CoInitialize(None)
        created = _co_create(ole32, clsid, iid, handle)
    if created != _S_OK or not handle:
        raise OSError(f"CoCreateInstance returned 0x{created & 0xFFFFFFFF:08x}")

    vtable = ctypes.cast(handle, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    started = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[_VTABLE_HR_INIT])(handle)
    if started != _S_OK:
        raise OSError(f"ITaskbarList::HrInit returned 0x{started & 0xFFFFFFFF:08x}")
    tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND)
    return _TaskbarList(
        add=partial(tab(vtable[_VTABLE_ADD_TAB]), handle),
        delete=partial(tab(vtable[_VTABLE_DELETE_TAB]), handle),
    )


def _co_create(ole32: Any, clsid: Any, iid: Any, handle: Any) -> int:
    """Ask COM for the taskbar object, returning the raw result."""
    import ctypes

    return int(
        ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            _CLSCTX_INPROC_SERVER,
            ctypes.byref(iid),
            ctypes.byref(handle),
        )
    )


def _guid_type() -> Any:
    """The GUID structure, built here because wintypes only exists on Windows."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = (
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        )

    return GUID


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
    # Debug rather than info: it is re-applied every time a window is shown,
    # and a dozen identical lines per meeting would bury something that matters.
    logger.debug(
        "%s is now %s screen capture",
        window.windowTitle() or type(window).__name__,
        "hidden from" if hidden else "visible to",
    )
    return True


def set_hidden_from_taskbar(window: QWidget, hidden: bool) -> bool:
    """Take the window's button off the taskbar, or put it back.

    Only a window with no parent has a button of its own. The text windows
    belong to the main one and never had one, so putting a button back for them
    would be inventing it rather than restoring it - which is why they are left
    alone here instead of being handed to the taskbar.
    """
    if window.parent() is not None:
        return True
    taskbar = _taskbar_list()
    if taskbar is None:
        return False
    result = (taskbar.delete if hidden else taskbar.add)(int(window.winId()))
    if result != _S_OK:
        logger.warning("The taskbar refused the change (0x%08x)", result & 0xFFFFFFFF)
        return False
    return True


def set_hidden_from_sharing(window: QWidget, hidden: bool) -> bool:
    """Both at once: the window out of capture, its button off the taskbar.

    Reported as one answer because it is one promise to the user. Half of it
    kept is not kept: a hidden window with a button still on the taskbar is
    still something the other participant is looking at.
    """
    from_capture = set_hidden_from_capture(window, hidden)
    from_taskbar = set_hidden_from_taskbar(window, hidden)
    return from_capture and from_taskbar
