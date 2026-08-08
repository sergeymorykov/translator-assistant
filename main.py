"""Application entry point.

Qt and asyncio share one loop through qasync, so audio, recognition and
translation run as coroutines in the interface thread without blocking it.
"""

from __future__ import annotations

import asyncio
import logging
import sys

import qasync
from PySide6.QtWidgets import QApplication

from app.composition import Application
from core.logging_setup import setup_logging
from ui.event_bridge import EventBridge
from ui.main_window import MainWindow

logger = logging.getLogger(__name__)


async def run() -> None:
    """Build the application, show the window and wait for it to close.

    Shutdown is driven by the window rather than by ``aboutToQuit``: quitting Qt
    tears the loop down immediately, which would kill the bus workers before
    they had a chance to finish.
    """
    application = Application()
    bridge = EventBridge(application.bus)
    window = MainWindow(application.bus, bridge)

    # Attach before starting: the session and pipeline state events are emitted
    # during start-up, and a bridge attached afterwards would miss them.
    bridge.attach()
    await application.start()
    window.show()

    closed = asyncio.Event()
    window.closed.connect(closed.set)
    try:
        await closed.wait()
    finally:
        bridge.detach()
        await application.stop()


def main() -> int:
    """Start Qt with an asyncio loop underneath it."""
    setup_logging()
    qt_app = QApplication(sys.argv)
    # Closing the window must not end the loop before the services are stopped.
    qt_app.setQuitOnLastWindowClosed(False)
    event_loop = qasync.QEventLoop(qt_app)
    asyncio.set_event_loop(event_loop)
    with event_loop:
        event_loop.run_until_complete(run())
    logger.info("Application closed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
