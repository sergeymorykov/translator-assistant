"""Conversation memory.

Records what both participants said, and hands the translator a window onto the
most recent turns of it. Without preceding context a model cannot resolve
pronouns, abbreviations and terminology, so the window is part of translation
quality, not a convenience feature.

The window and the record are deliberately different lengths. The window is
short because a long history costs tokens and dilutes the phrase actually being
translated; the record is the whole meeting, because that is what the log shows
and what an export writes out. One owner keeps them from disagreeing.

Turns are ordered by when they were said, not by when their translation came
back. The two pipelines run independently and at different speeds - an outbound
turn is not finished until its prompt has been spoken - so arrival order
interleaves a conversation wrongly, and a model handed the result reads a reply
before the question it answers.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Iterable
from dataclasses import replace
from uuid import UUID

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.answer import AnswerSuggested
from core.events.audio import UtteranceCaptured
from core.events.conversation import (
    ConversationCleared,
    ConversationContextChanged,
    ConversationTurnUpdated,
    ConversationUpdated,
)
from core.events.translation import TranslationCompleted, TranslationSkipped
from core.events.ui import ConversationClearRequested
from core.logging_setup import event_context
from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationTurn, ConversationWindow
from core.models.enums import PipelineId, Speaker

logger = logging.getLogger(__name__)

_PENDING_LIMIT = 64
"""Utterances that may be in flight at once, generously. Only a bound."""


def _in_spoken_order(turns: Iterable[ConversationTurn]) -> tuple[ConversationTurn, ...]:
    """Sort by when the turns were said.

    Python's sort is stable, so two turns stamped identically keep the order
    they arrived in rather than swapping about between calls.
    """
    return tuple(sorted(turns, key=lambda turn: turn.created_at))


def _speaker_of(pipeline: PipelineId | None) -> Speaker:
    """Conversation turns always belong to one pipeline, hence to one speaker."""
    if pipeline is None:
        raise ValueError("conversation events must belong to a pipeline")
    return pipeline.speaker


class ConversationMemory:
    """Builds the conversation log from both pipelines."""

    def __init__(
        self,
        bus: EventBus,
        *,
        size: int = settings.CONVERSATION_CONTEXT_SIZE,
        log_limit: int = settings.CONVERSATION_LOG_LIMIT,
    ) -> None:
        if size <= 0:
            raise ValueError("conversation context size must be positive")
        if log_limit < size:
            raise ValueError("the conversation log cannot be shorter than its window")
        self._bus = bus
        self._turns: deque[ConversationTurn] = deque(maxlen=size)
        self._log: deque[ConversationTurn] = deque(maxlen=log_limit)
        self._spoken_at: dict[UUID, float] = {}
        self._answers: dict[UUID, SuggestedAnswer] = {}
        self._subscriptions: list[Subscription] = []

    @property
    def size(self) -> int:
        """Maximum number of turns the translator is shown."""
        maxlen = self._turns.maxlen
        assert maxlen is not None
        return maxlen

    def window(self) -> ConversationWindow:
        """Current context window, in the order the turns were spoken."""
        return ConversationWindow(turns=_in_spoken_order(self._turns))

    def transcript(self) -> tuple[ConversationTurn, ...]:
        """Everything said since the conversation was last cleared, in order."""
        return _in_spoken_order(self._log)

    def start(self) -> None:
        """Subscribe to both pipelines."""
        if self._subscriptions:
            return
        self._subscriptions = [
            self._bus.subscribe(
                UtteranceCaptured, self._on_captured, policy=OverflowPolicy.UNBOUNDED
            ),
            self._bus.subscribe(
                AnswerSuggested, self._on_answer, policy=OverflowPolicy.UNBOUNDED
            ),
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

    async def _on_answer(self, event: AnswerSuggested) -> None:
        """Keep the suggested reply with the turn it answers.

        Either can arrive first - they are produced concurrently - so the answer
        is stashed when its turn is not recorded yet and attached on arrival.
        """
        self._answers[event.correlation_id] = event.answer
        while len(self._answers) > _PENDING_LIMIT:
            del self._answers[next(iter(self._answers))]
        updated = self._attach(event.correlation_id)
        if updated is not None:
            self._bus.publish(
                ConversationTurnUpdated(
                    correlation_id=event.correlation_id, pipeline=event.pipeline, turn=updated
                )
            )

    def _attach(self, correlation_id: UUID) -> ConversationTurn | None:
        """Put the stashed answer onto the recorded turn, in both views."""
        answer = self._answers.get(correlation_id)
        if answer is None:
            return None
        updated: ConversationTurn | None = None
        for store in (self._turns, self._log):
            for index, turn in enumerate(store):
                if turn.correlation_id == correlation_id:
                    updated = replace(turn, answer=answer)
                    store[index] = updated
        if updated is not None:
            del self._answers[correlation_id]
        return updated

    async def _on_captured(self, event: UtteranceCaptured) -> None:
        """Remember when an utterance was spoken, for ordering it later."""
        self._spoken_at[event.correlation_id] = event.created_at
        while len(self._spoken_at) > _PENDING_LIMIT:
            # An utterance recognition threw away never produces a turn; without
            # this its timestamp would sit here for the rest of the meeting.
            del self._spoken_at[next(iter(self._spoken_at))]

    def _spoken_at_of(self, event: TranslationCompleted | TranslationSkipped) -> float:
        """When the utterance was said.

        Falls back to the translation's own time for a turn that reached the bus
        without a captured utterance behind it.
        """
        return self._spoken_at.pop(event.correlation_id, event.created_at)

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
                created_at=self._spoken_at_of(event),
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
                created_at=self._spoken_at_of(event),
            ),
            event,
        )

    async def _on_clear(self, event: ConversationClearRequested) -> None:
        self._turns.clear()
        self._log.clear()
        self._spoken_at.clear()
        self._answers.clear()
        self._bus.publish(ConversationCleared(correlation_id=event.correlation_id))
        self._bus.publish(
            ConversationContextChanged(correlation_id=event.correlation_id, window=self.window())
        )

    def _append(
        self, turn: ConversationTurn, source: TranslationCompleted | TranslationSkipped
    ) -> None:
        self._turns.append(turn)
        self._log.append(turn)
        # The reply may have been suggested before the translation came back.
        self._attach(turn.correlation_id)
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
