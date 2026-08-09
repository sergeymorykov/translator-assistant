"""Suggested reply events. Inbound pipeline only.

A reply is suggested for what the remote participant said, so it carries the
correlation of their utterance - the answer and the question it answers are one
turn of the conversation, and the latency of one is the latency of the other.

The suggestion is offered, never sent anywhere: the user reads it, decides, and
says it themselves. Nothing here reaches the meeting.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event
from core.models.answer import SuggestedAnswer


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerRequested(Event):
    """A remote turn is being considered for a reply."""

    question: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerSuggested(Event):
    """A reply is ready, in both languages."""

    question: str
    answer: SuggestedAnswer


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerDeclined(Event):
    """No reply was suggested, and why.

    Either the model found nothing to answer, or it could not be reached. The
    interface says which: silence for the first is correct, silence for the
    second is a fault the user should know about.
    """

    question: str
    reason: str
    failed: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class MeetingBriefChanged(Event):
    """What the meeting is about, as the user described it."""

    brief: str
