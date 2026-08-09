"""Suggested reply protocol.

Unlike every other provider here this one does not stream, and the reason is in
the measurements: 92% of a reply's latency lands before the first token, and the
tail is 244 ms. Streaming would buy that tail and cost the ability to show the
answer at all until it is whole - half of a suggested sentence cannot be read
out loud, and the two languages only make sense together.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow


@runtime_checkable
class AnswerProvider(Protocol):
    """Suggests what the user could say back."""

    async def suggest(
        self, question: str, *, brief: str, context: ConversationWindow
    ) -> SuggestedAnswer:
        """Propose a reply in English and in Russian.

        ``brief`` is what the user wrote about the meeting before it started;
        without it the model has no idea what the conversation is about until
        enough of it has happened. An empty answer means there was nothing to
        reply to, which is a normal outcome, not a failure.
        """
        ...

    async def aclose(self) -> None:
        """Release the underlying connection."""
        ...
