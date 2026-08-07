"""Conversation memory.

Keeps the last N turns of both participants and publishes the window handed to
the translator. Without preceding context a model cannot resolve pronouns,
abbreviations and terminology, so this is part of translation quality, not a
convenience feature.
"""

from __future__ import annotations

import logging
from collections import deque

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.conversation import (
    ConversationCleared,
    ConversationContextChanged,
    ConversationUpdated,
)
from core.events.translation import TranslationCompleted, TranslationSkipped
from core.events.ui import ConversationClearRequested
from core.logging_setup import event_context
from core.models.conversation import ConversationTurn, ConversationWindow
from core.models.enums import PipelineId, Speaker

logger = logging.getLogger(__name__)


def _speaker_of(pipeline: PipelineId | None) -> Speaker:
    """Conversation turns always belong to one pipeline, hence to one speaker."""
    if pipeline is None:
        raise ValueError("conversation events must belong to a pipeline")
    return pipeline.speaker


class ConversationMemory:
    """Builds the conversation log from both pipelines."""

    def __init__(self, bus: EventBus, *, size: int = settings.CONVERSATION_CONTEXT_SIZE) -> None:
        if size <= 0:
            raise ValueError("conversation context size must be positive")
        self._bus = bus
        self._turns: deque[ConversationTurn] = deque(maxlen=size)
        self._subscriptions: list[Subscription] = []

    @property
    def size(self) -> int:
        """Maximum number of remembered turns."""
        maxlen = self._turns.maxlen
        assert maxlen is not None
        return maxlen

    def window(self) -> ConversationWindow:
        """Current context window."""
        return ConversationWindow(turns=tuple(self._turns))

    def start(self) -> None:
        """Subscribe to both pipelines."""
        if self._subscriptions:
            return
        self._subscriptions = [
            self._bus.subscribe(
                TranslationCompleted, self._on_translated, policy=OverflowPolicy.UNBOUNDED
            ),
            self._bus.subscribe(
                TranslationSkipped, self._on_skipped, policy=OverflowPolicy.UNBOUNDED
            ),
            self._bus.subscribe(
                ConversationClearRequested, self._on_clear, policy=OverflowPolicy.UNBOUNDED
            ),
        ]

    def stop(self) -> None:
        """Unsubscribe from the bus."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()

    async def _on_translated(self, event: TranslationCompleted) -> None:
        self._append(
            ConversationTurn(
                correlation_id=event.correlation_id,
                speaker=_speaker_of(event.pipeline),
                source_text=event.source_text,
                translated_text=event.translated_text,
                source_language=event.source_language,
                target_language=event.target_language,
                confidence=event.confidence,
                created_at=event.created_at,
            ),
            event,
        )

    async def _on_skipped(self, event: TranslationSkipped) -> None:
        """Degraded mode: remember the original text so context is not lost."""
        self._append(
            ConversationTurn(
                correlation_id=event.correlation_id,
                speaker=_speaker_of(event.pipeline),
                source_text=event.source_text,
                translated_text=event.source_text,
                source_language=event.source_language,
                target_language=event.source_language,
                confidence=event.confidence,
                created_at=event.created_at,
            ),
            event,
        )

    async def _on_clear(self, event: ConversationClearRequested) -> None:
        self._turns.clear()
        self._bus.publish(ConversationCleared(correlation_id=event.correlation_id))
        self._bus.publish(
            ConversationContextChanged(correlation_id=event.correlation_id, window=self.window())
        )

    def _append(
        self, turn: ConversationTurn, source: TranslationCompleted | TranslationSkipped
    ) -> None:
        self._turns.append(turn)
        logger.info("Turn from %s recorded", turn.speaker.value, extra=event_context(source))
        self._bus.publish(
            ConversationUpdated(
                correlation_id=source.correlation_id, pipeline=source.pipeline, turn=turn
            )
        )
        self._bus.publish(
            ConversationContextChanged(
                correlation_id=source.correlation_id,
                pipeline=source.pipeline,
                window=self.window(),
            )
        )
