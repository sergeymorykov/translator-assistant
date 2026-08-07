"""Translation events.

The inbound pipeline produces EN -> RU and the outbound pipeline RU -> EN; the
event types are shared and the direction lives in the fields.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event, Language


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationStarted(Event):
    """Translation of an utterance began."""

    source_language: Language
    target_language: Language


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationPartial(Event):
    """Streaming chunk from the translation provider."""

    text_delta: str
    text_so_far: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationCompleted(Event):
    """Final translation of one utterance."""

    source_text: str
    translated_text: str
    source_language: Language
    target_language: Language
    confidence: float = 1.0


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationSkipped(Event):
    """Degraded mode: the original recognized text is shown instead."""

    source_text: str
    source_language: Language
    reason: str
    confidence: float = 1.0
