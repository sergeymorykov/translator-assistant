"""Suggesting what to say back to the other participant.

Runs beside the translation of their question rather than after it. The two are
independent - both start from the recognized English - and the endpoint spends
2-3 s on each, so running them in turn would put the suggestion six seconds
behind a question the user is already being expected to answer.

The suggestion is offered and nothing more. It is shown in both languages and
handed to the prompter, which the user listens to and then speaks for
themselves; nothing is sent to the meeting.
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from core.event_bus import EventBus
from core.events.answer import AnswerDeclined, AnswerRequested, AnswerSuggested
from core.events.base import PipelineId
from core.logging_setup import log_context
from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from pipeline.failure_reporter import FailureReporter
from pipeline.utterance import Recognized, UtteranceProcessor
from services.answer.answer_provider import AnswerProvider
from services.errors import ProviderError
from services.meeting import MeetingBrief

logger = logging.getLogger(__name__)

_NOTHING_TO_ANSWER = "the other participant asked nothing"


async def translate_and_answer(
    processor: UtteranceProcessor,
    answering: AnsweringStage,
    recognized: Recognized,
    *,
    correlation_id: UUID,
    pipeline: PipelineId,
    context: ConversationWindow,
) -> tuple[str | None, SuggestedAnswer | None]:
    """Translate what was said and, for the meeting, suggest a reply.

    Together rather than in turn: both start from the same recognized text and
    each costs the endpoint seconds, so in turn the suggestion would arrive six
    seconds into a silence the user is expected to fill.
    """
    translating = processor.translate(
        recognized, correlation_id=correlation_id, pipeline=pipeline, context=context
    )
    if pipeline.uses_prompter:
        return await translating, None
    return await asyncio.gather(
        translating,
        answering.suggest(recognized.text, correlation_id=correlation_id, context=context),
    )


def english_of(answer: SuggestedAnswer | None) -> str | None:
    """What the prompter would say, when a reply was suggested at all."""
    return None if answer is None else answer.english


def build_answering(
    bus: EventBus,
    *,
    answerer: AnswerProvider | None,
    brief: MeetingBrief | None,
    degradation: DegradationPolicy,
    enabled: bool,
) -> AnsweringStage:
    """The stage, switched off when there is no one to ask.

    A missing provider means no key was configured. Suggestions then stay off
    rather than falling back to something: a placeholder reply is read out loud
    by the user, which is worse than having none.
    """
    return AnsweringStage(
        bus,
        provider=answerer if answerer is not None else _Unavailable(),
        brief=brief if brief is not None else MeetingBrief(bus),
        degradation=degradation,
        enabled=enabled and answerer is not None,
    )


class _Unavailable:
    """Stands in for a provider that was never configured, and is never asked."""

    async def suggest(
        self, question: str, *, brief: str, context: ConversationWindow
    ) -> SuggestedAnswer:
        raise ProviderError(ServiceKind.TRANSLATION, "suggestions are not configured")

    async def aclose(self) -> None:
        return None


class AnsweringStage:
    """Turns a question from the meeting into something the user could say."""

    def __init__(
        self,
        bus: EventBus,
        *,
        provider: AnswerProvider,
        brief: MeetingBrief,
        degradation: DegradationPolicy,
        enabled: bool = True,
    ) -> None:
        self._bus = bus
        self._provider = provider
        self._brief = brief
        self._degradation = degradation
        self._enabled = enabled
        self._degrade = FailureReporter(bus, degradation).report

    @property
    def enabled(self) -> bool:
        """Whether replies are being suggested at all."""
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Switch suggestions on or off; translation is unaffected either way."""
        self._enabled = enabled

    async def suggest(
        self, question: str, *, correlation_id: UUID, context: ConversationWindow
    ) -> SuggestedAnswer | None:
        """Offer a reply. ``None`` when none was offered, for any reason."""
        if not self._enabled or not question.strip():
            return None
        pipeline = PipelineId.INBOUND
        self._bus.publish(
            AnswerRequested(correlation_id=correlation_id, pipeline=pipeline, question=question)
        )
        try:
            answer = await self._provider.suggest(
                question, brief=self._brief.text, context=context
            )
        except ProviderError as error:
            self._on_failure(error, question, correlation_id)
            return None
        self._degradation.on_success(ServiceKind.TRANSLATION)
        if answer.is_empty:
            self._decline(question, correlation_id, _NOTHING_TO_ANSWER, failed=False)
            return None
        self._bus.publish(
            AnswerSuggested(
                correlation_id=correlation_id,
                pipeline=pipeline,
                question=question,
                answer=answer,
            )
        )
        return answer

    def _on_failure(self, error: ProviderError, question: str, correlation_id: UUID) -> None:
        """A suggestion that could not be made must not look like one refused."""
        logger.warning(
            "No suggestion for this question: %s",
            error.message,
            extra=log_context(pipeline=PipelineId.INBOUND, correlation_id=correlation_id),
        )
        self._decline(question, correlation_id, error.message, failed=True)

    def _decline(
        self, question: str, correlation_id: UUID, reason: str, *, failed: bool
    ) -> None:
        self._bus.publish(
            AnswerDeclined(
                correlation_id=correlation_id,
                pipeline=PipelineId.INBOUND,
                question=question,
                reason=reason,
                failed=failed,
            )
        )
