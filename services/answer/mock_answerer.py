"""Deterministic suggested replies.

Echoes the question back in a fixed shape, so the pipeline, the interface and
the prompter can be exercised without a key, a network or a bill.
"""

from __future__ import annotations

import asyncio

from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError

_NOT_A_QUESTION = "ok"
"""What a remote turn looks like when there is nothing to answer."""


class MockAnswerProvider:
    """Suggests a predictable reply, or none at all."""

    def __init__(self, *, delay: float = 0.0, available: bool = True) -> None:
        self._delay = delay
        self._available = available
        self._closed = False
        self.last_brief: str | None = None
        """The notes of the most recent request, so the wiring can be asserted."""
        self.last_context: ConversationWindow | None = None

    def set_available(self, available: bool) -> None:
        """Simulate the service going down or recovering."""
        self._available = available

    async def suggest(
        self, question: str, *, brief: str, context: ConversationWindow
    ) -> SuggestedAnswer:
        """Answer anything that is not the agreed non-question."""
        self._guard()
        self.last_brief = brief
        self.last_context = context
        if self._delay:
            await asyncio.sleep(self._delay)
        if not question.strip() or question.strip().lower() == _NOT_A_QUESTION:
            return SuggestedAnswer(english="", russian="")
        return SuggestedAnswer(
            english=f"Answer to: {question}",
            russian=f"Ответ на: {question}",
        )

    async def aclose(self) -> None:
        """Mark the provider as closed."""
        self._closed = True

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "provider is closed")
        if not self._available:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "suggestions are unavailable")
