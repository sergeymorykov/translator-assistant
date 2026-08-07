"""Speech recognition events.

``speaker`` is available on every event through :class:`~core.events.base.Event`.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event, Language


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptionStarted(Event):
    """Recognition of an utterance began."""

    language: Language


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptPartial(Event):
    """Intermediate hypothesis, may still change."""

    text: str
    language: Language
    confidence: float


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptFinalized(Event):
    """Final recognition result for one utterance."""

    text: str
    language: Language
    confidence: float
    duration_ms: float

    @property
    def is_empty(self) -> bool:
        """True when nothing intelligible was recognized."""
        return not self.text.strip()
