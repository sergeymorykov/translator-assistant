"""Conversation models.

Translation is never performed on an isolated phrase: the last turns of both
speakers are needed to resolve pronouns, abbreviations and terminology.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from core.models.answer import SuggestedAnswer
from core.models.enums import Language, Speaker


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationTurn:
    """One utterance of one participant, with its translation."""

    correlation_id: UUID
    speaker: Speaker
    source_text: str
    translated_text: str
    source_language: Language
    target_language: Language
    confidence: float
    created_at: float
    answer: SuggestedAnswer | None = None
    """The reply suggested for this turn, once there is one.

    Attached afterwards rather than passed in: the translation and the
    suggestion are produced concurrently and either can finish first.
    """

    @property
    def is_translated(self) -> bool:
        """False when translation was skipped and the original text is shown."""
        return self.translated_text != self.source_text


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationWindow:
    """Immutable slice of the most recent turns handed to the translator."""

    turns: tuple[ConversationTurn, ...] = field(default=())

    def __len__(self) -> int:
        return len(self.turns)

    @property
    def is_empty(self) -> bool:
        """True when there is no preceding context yet."""
        return not self.turns

    def as_transcript(self) -> str:
        """Plain text rendering of the window for an LLM prompt."""
        return "\n".join(f"{turn.speaker.value}: {turn.source_text}" for turn in self.turns)
