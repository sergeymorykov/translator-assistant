"""The Windows libraries the interface talks to directly.

Two things the interface needs are not in Qt: keeping a window out of screen
capture, and a key combination that works while another program has the focus.
Both go through ``user32``, so it is loaded once here rather than in each of
them. Each caller declares the signatures of the functions it uses; they are
attributes of the library object and do not collide.

Off Windows there is nothing to load and the answer is None, which every caller
turns into a feature that is simply unavailable.
"""

from __future__ import annotations

import logging
import sys
from functools import lru_cache
from typing import Any

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def user32() -> Any | None:
    """``user32.dll``, or None where there is no Windows to load it from."""
    if sys.platform != "win32":
        logger.info("Windows-only features of the interface are unavailable here")
        return None
    try:
        import ctypes

        return ctypes.WinDLL("user32", use_last_error=True)
    except Exception:
        logger.warning("Cannot load user32", exc_info=True)
        return None
