"""A scripted interviewer.

Asks from a fixed list, so the rehearsal loop, the recognition of the answer and
the interface can be exercised without a key or a network.
"""

from __future__ import annotations

import asyncio

from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError
from services.practice.interviewer import Exchange

_SCRIPT = (
    "What is your research about?",
    "Why does that matter in practice?",
    "What would you like to do next?",
)


class MockInterviewer:
    """Asks the next scripted question, then runs out."""

    def __init__(
        self,
        questions: tuple[str, ...] = _SCRIPT,
        *,
        delay: float = 0.0,
        available: bool = True,
    ) -> None:
        self._questions = questions
        self._delay = delay
        self._available = available
        self._closed = False
        self.last_brief: str | None = None
        """The notes of the most recent request, so the wiring can be asserted."""
        self.last_asked: tuple[Exchange, ...] = ()

    def set_available(self, available: bool) -> None:
        """Simulate the service going down or recovering."""
        self._available = available

    async def ask(self, *, brief: str, asked: tuple[Exchange, ...]) -> str:
        """The next question, or nothing once the script is finished."""
        self._guard()
        self.last_brief = brief
        self.last_asked = asked
        if self._delay:
            await asyncio.sleep(self._delay)
        if len(asked) >= len(self._questions):
            return ""
        return self._questions[len(asked)]

    async def aclose(self) -> None:
        """Mark the provider as closed."""
        self._closed = True

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "provider is closed")
        if not self._available:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "rehearsal is unavailable")
