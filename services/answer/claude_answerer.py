"""Suggested replies from Claude.

One call returns both languages. Generating the English and then translating it
would be two round trips, and the endpoint spends 2-3 s on each - by the time
the second came back the conversation would have moved on.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from config import settings
from config.prompts import ANSWER_MARKERS, ANSWER_SUGGESTION_PROMPT, NO_ANSWER
from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow
from core.models.health import ServiceKind
from services.claude_client import build_client
from services.errors import ProviderError, ProviderUnavailableError

logger = logging.getLogger(__name__)

_EMPTY = SuggestedAnswer(english="", russian="")

_HIJACK_MARKERS = ("i'm kiro", "i am kiro", "i cannot help with", "i can't discuss")
"""The endpoint answering as its own persona instead of doing the work."""


class ClaudeAnswerProvider:
    """Suggests a reply to what the other participant just said."""

    def __init__(
        self,
        *,
        model: str = settings.ANSWER_MODEL,
        max_tokens: int = settings.ANSWER_MAX_TOKENS,
        timeout: float = settings.TRANSLATION_TIMEOUT_S,
        deadline: float = settings.ANSWER_DEADLINE_S,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._deadline = deadline
        self._client = client
        self._closed = False

    @property
    def model(self) -> str:
        """The model this instance talks to."""
        return self._model

    async def preload(self) -> bool:
        """Build the client before the first question needs it."""
        try:
            await asyncio.to_thread(self._acquire)
        except ProviderError as error:
            logger.warning("Answer suggestions unavailable: %s", error.message)
            return False
        return True

    async def suggest(
        self, question: str, *, brief: str, context: ConversationWindow
    ) -> SuggestedAnswer:
        """Propose a reply in English and in Russian."""
        self._guard()
        if not question.strip():
            return _EMPTY
        client = self._acquire()
        try:
            async with asyncio.timeout(self._deadline):
                reply = await client.messages.create(
                    model=self._model,
                    max_tokens=self._max_tokens,
                    system=ANSWER_SUGGESTION_PROMPT,
                    messages=[{"role": "user", "content": _prompt(question, brief, context)}],
                )
        except TimeoutError as error:
            raise ProviderError(
                ServiceKind.TRANSLATION,
                f"the suggestion took longer than {self._deadline:.0f} s",
            ) from error
        except Exception as error:
            raise ProviderError(ServiceKind.TRANSLATION, f"suggestion failed: {error}") from error
        return _parse(_text_of(reply))

    async def aclose(self) -> None:
        """Release the HTTP client."""
        self._closed = True
        client, self._client = self._client, None
        if client is not None:
            await client.close()

    # -- internals ---------------------------------------------------------

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "provider is closed")

    def _acquire(self) -> Any:
        if self._client is None:
            self._client = build_client(
                timeout=self._timeout, service=ServiceKind.TRANSLATION
            )
        return self._client


def _prompt(question: str, brief: str, context: ConversationWindow) -> str:
    """What was said, what came before it, and what the meeting is about."""
    parts = []
    if brief.strip():
        parts.append(f"Notes about this meeting:\n{brief.strip()}")
    if not context.is_empty:
        parts.append(f"The conversation so far:\n{context.as_transcript()}")
    parts.append(f"The other participant just said:\n{question}")
    return "\n\n".join(parts)


def _text_of(reply: Any) -> str:
    """The text of a reply, whatever shape the SDK returned it in."""
    blocks = getattr(reply, "content", None) or []
    return "".join(str(getattr(block, "text", "")) for block in blocks)


def _parse(reply: str) -> SuggestedAnswer:
    """Split the two languages apart, or decide there is no answer.

    Anything that does not parse is treated as no answer rather than shown: a
    suggestion the user reads out loud has to be one the model actually meant.
    """
    cleaned = reply.strip()
    lowered = cleaned.lower()
    if not cleaned or NO_ANSWER.lower() in lowered:
        return _EMPTY
    if any(marker in lowered for marker in _HIJACK_MARKERS):
        logger.warning("Suggestion replaced by an assistant persona: %s", cleaned[:80])
        raise ProviderError(
            ServiceKind.TRANSLATION, "the endpoint answered as an assistant"
        )
    english_at = cleaned.find(ANSWER_MARKERS[0])
    russian_at = cleaned.find(ANSWER_MARKERS[1])
    if english_at < 0 or russian_at < english_at:
        logger.warning("Unparsable suggestion, ignoring it: %s", cleaned[:80])
        return _EMPTY
    english = cleaned[english_at + len(ANSWER_MARKERS[0]) : russian_at].strip()
    russian = cleaned[russian_at + len(ANSWER_MARKERS[1]) :].strip()
    if not english:
        return _EMPTY
    return SuggestedAnswer(english=english, russian=russian)
