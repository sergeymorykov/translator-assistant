"""What the meeting is about, as the user described it beforehand.

``ConversationMemory`` only knows what has already been said, so at the start of
a meeting it knows nothing - which is exactly when terminology, project names
and abbreviations are most likely to be got wrong. The brief is the part the
user can supply in advance: the topic, who the other participant is, the facts
they expect to be asked about.

It is deliberately a separate thing from the conversation window. The window
moves and expires; the brief stands for the whole meeting.
"""

from __future__ import annotations

import logging

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.answer import MeetingBriefChanged

logger = logging.getLogger(__name__)


class MeetingBrief:
    """Holds the notes the user wrote about this meeting."""

    def __init__(self, bus: EventBus, *, max_chars: int = settings.MEETING_BRIEF_MAX_CHARS) -> None:
        if max_chars <= 0:
            raise ValueError("the brief must be allowed at least one character")
        self._bus = bus
        self._max_chars = max_chars
        self._text = ""
        self._subscription: Subscription | None = None

    @property
    def text(self) -> str:
        """The notes, as they will be sent."""
        return self._text

    @property
    def is_empty(self) -> bool:
        """True when the user wrote nothing."""
        return not self._text

    def start(self) -> None:
        """Follow what the user types."""
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                MeetingBriefChanged, self._on_changed, policy=OverflowPolicy.UNBOUNDED
            )

    def stop(self) -> None:
        """Stop following, keeping what was written."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None

    async def _on_changed(self, event: MeetingBriefChanged) -> None:
        self._text = _trim(event.brief, self._max_chars)
        logger.info("Meeting notes updated: %d character(s)", len(self._text))


def _trim(brief: str, limit: int) -> str:
    """Keep the notes within what is worth sending on every question."""
    text = brief.strip()
    if len(text) <= limit:
        return text
    logger.warning("Meeting notes truncated to %d characters", limit)
    return text[:limit].rstrip()
