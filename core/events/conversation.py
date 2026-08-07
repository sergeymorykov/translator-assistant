"""Conversation log and context events.

``ConversationUpdated`` and ``ConversationContextChanged`` are separate on
purpose: the UI cares about each new turn, while the translator needs the
current window handed to the model.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event
from core.models.conversation import ConversationTurn, ConversationWindow


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationUpdated(Event):
    """A turn was appended to the conversation log."""

    turn: ConversationTurn


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationContextChanged(Event):
    """The window of turns passed to the translator changed."""

    window: ConversationWindow


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationCleared(Event):
    """The user started a new conversation."""
