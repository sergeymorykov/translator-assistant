"""Bus to Qt for the text desk.

Its own object rather than three more signals on the main bridge, for the same
reason the desk is its own window: nothing here belongs to a pipeline, nothing
is measured against the latency budget, and the whole feature can be followed -
or removed - in one file.

Owned and attached by :class:`~ui.event_bridge.EventBridge`, so subscription to
the bus still happens in exactly one place.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.text_desk import TextAnalyzed, TextDeskFailed, TextTranslated

_KEEP_ALL = OverflowPolicy.UNBOUNDED
"""An answer the user waited a minute for must not be dropped as stale."""


class TextDeskBridge(QObject):
    """Re-emits what came back from a pasted text as Qt signals."""

    translated = Signal(str, object, object)
    """The translation, and the two languages it went between."""
    analyzed = Signal(str)
    """What the text deals with and what its author says about it."""
    failed = Signal(object, str)
    """Which of the two tools could not answer, and why."""

    def __init__(self, bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bus = bus

    def subscribe(self) -> list[Subscription]:
        """Subscriptions for the owner to hold and release."""
        subscribe = self._bus.subscribe
        return [
            subscribe(TextTranslated, self._on_translated, policy=_KEEP_ALL),
            subscribe(TextAnalyzed, self._on_analyzed, policy=_KEEP_ALL),
            subscribe(TextDeskFailed, self._on_failed, policy=_KEEP_ALL),
        ]

    async def _on_translated(self, event: TextTranslated) -> None:
        translation = event.translation
        self.translated.emit(translation.text, translation.source, translation.target)

    async def _on_analyzed(self, event: TextAnalyzed) -> None:
        self.analyzed.emit(event.analysis)

    async def _on_failed(self, event: TextDeskFailed) -> None:
        self.failed.emit(event.tool, event.reason)
