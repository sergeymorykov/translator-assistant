"""An interviewer backed by Claude.

Given the notes and the exchange so far, it asks the next question. The whole
exchange is sent every time rather than kept on the server: a rehearsal is short,
and this keeps restarting one from inheriting the last.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from config import settings
from config.prompts import INTERVIEWER_PROMPT
from core.models.health import ServiceKind
from services.claude_client import build_client
from services.errors import ProviderError, ProviderUnavailableError
from services.practice.interviewer import Exchange

logger = logging.getLogger(__name__)

_HIJACK_MARKERS = ("i'm kiro", "i am kiro", "i cannot help with", "i can't discuss")


class ClaudeInterviewer:
    """Asks what a person in that meeting would ask."""

    def __init__(
        self,
        *,
        model: str = settings.INTERVIEWER_MODEL,
        max_tokens: int = settings.INTERVIEWER_MAX_TOKENS,
        timeout: float = settings.TRANSLATION_TIMEOUT_S,
        deadline: float = settings.INTERVIEWER_DEADLINE_S,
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
            logger.warning("Rehearsal unavailable: %s", error.message)
            return False
        return True

    async def ask(self, *, brief: str, asked: tuple[Exchange, ...]) -> str:
        """The next question in English."""
        self._guard()
        client = self._acquire()
        try:
            async with asyncio.timeout(self._deadline):
                reply = await client.messages.create(
                    model=self._model,
                    max_tokens=self._max_tokens,
                    system=INTERVIEWER_PROMPT,
                    messages=[{"role": "user", "content": _prompt(brief, asked)}],
                )
        except TimeoutError as error:
            raise ProviderError(
                ServiceKind.TRANSLATION,
                f"the question took longer than {self._deadline:.0f} s",
            ) from error
        except Exception as error:
            raise ProviderError(ServiceKind.TRANSLATION, f"question failed: {error}") from error
        return _clean(_text_of(reply))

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


def _prompt(brief: str, asked: tuple[Exchange, ...]) -> str:
    """The topic, and how far the conversation has got."""
    parts = []
    if brief.strip():
        parts.append(f"Notes the student wrote about their work:\n{brief.strip()}")
    if asked:
        exchange = "\n".join(
            f"You asked: {item.question}\nThey answered: {item.answer or '(nothing yet)'}"
            for item in asked
        )
        parts.append(f"The conversation so far:\n{exchange}")
        parts.append("Ask your next question.")
    else:
        parts.append("Open the conversation with your first question.")
    return "\n\n".join(parts)


def _text_of(reply: Any) -> str:
    """The text of a reply, whatever shape the SDK returned it in."""
    blocks = getattr(reply, "content", None) or []
    return "".join(str(getattr(block, "text", "")) for block in blocks)


def _clean(reply: str) -> str:
    """One question, without the quotation marks a model likes to add."""
    question = reply.strip().strip('"').strip()
    if any(marker in question.lower() for marker in _HIJACK_MARKERS):
        logger.warning("Interviewer replaced by an assistant persona: %s", question[:80])
        raise ProviderError(ServiceKind.TRANSLATION, "the endpoint answered as an assistant")
    return question
