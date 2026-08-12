"""The text desk backed by Claude.

Same endpoint as everything else, different budget. A pasted passage is hundreds
of times longer than an utterance, so the token limit and the deadline here are
measured in whole texts and minutes rather than in phrases and seconds - nothing
on this path makes anybody wait in a conversation.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from config import settings
from config.prompts import (
    TEXT_ANALYSIS_PROMPT,
    TEXT_REVISION_PROMPT,
    TEXT_TRANSLATION_PROMPT,
)
from core.models.enums import Language
from core.models.health import ServiceKind
from core.models.text_desk import TranslatedText
from services.claude_client import build_client
from services.claude_reply import is_persona, text_of
from services.errors import ProviderError, ProviderUnavailableError
from services.text_desk.direction import detect_source

logger = logging.getLogger(__name__)

_LANGUAGE_NAMES = {Language.RU: "Russian", Language.EN: "English"}


class ClaudeTextDesk:
    """Translates a pasted text, or says what it is about."""

    def __init__(
        self,
        *,
        model: str = settings.TEXT_DESK_MODEL,
        max_tokens: int = settings.TEXT_DESK_MAX_TOKENS,
        timeout: float = settings.TEXT_DESK_TIMEOUT_S,
        deadline: float = settings.TEXT_DESK_DEADLINE_S,
        review: bool = settings.TEXT_DESK_REVIEW,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._deadline = deadline
        self._review = review
        self._client = client
        self._closed = False

    @property
    def model(self) -> str:
        """The model this instance talks to."""
        return self._model

    async def preload(self) -> bool:
        """Build the client before the first text needs it."""
        try:
            await asyncio.to_thread(self._acquire)
        except ProviderError as error:
            logger.warning("The text desk is unavailable: %s", error.message)
            return False
        return True

    async def translate(self, text: str) -> TranslatedText:
        """The whole passage in the other language, checked before it is shown."""
        source = detect_source(text)
        target = source.opposite
        instruction = (
            f"Translate this {_LANGUAGE_NAMES[source]} text into "
            f"{_LANGUAGE_NAMES[target]}:\n\n{text}"
        )
        draft = await self._ask(TEXT_TRANSLATION_PROMPT, instruction, "translation")
        final = await self._revise(text, draft, target) if self._review else draft
        return TranslatedText(text=final, source=source, target=target)

    async def _revise(self, original: str, draft: str, target: Language) -> str:
        """Read the draft against the original and correct what drifted.

        A separate pass rather than a longer prompt, because the first pass
        cannot see its own additions: it is writing fluent prose, and a word
        that makes the sentence better reads as belonging there. Shown both
        texts side by side, the same model finds them.

        A review that fails leaves the draft standing. A translation nobody
        checked is worth more than an empty field.
        """
        request = (
            f"The original text:\n\n{original}\n\n"
            f"The draft translation into {_LANGUAGE_NAMES[target]}:\n\n{draft}"
        )
        try:
            return await self._ask(TEXT_REVISION_PROMPT, request, "revision")
        except ProviderError as error:
            logger.warning("The translation could not be checked: %s", error.message)
            return draft

    async def analyze(self, text: str) -> str:
        """What the text deals with and what its author says about it."""
        return await self._ask(TEXT_ANALYSIS_PROMPT, f"The text:\n\n{text}", "analysis")

    async def aclose(self) -> None:
        """Release the HTTP client."""
        self._closed = True
        client, self._client = self._client, None
        if client is not None:
            await client.close()

    # -- internals ---------------------------------------------------------

    async def _ask(self, system: str, content: str, job: str) -> str:
        """One request, bounded, with a reply that is really the work."""
        self._guard()
        client = self._acquire()
        try:
            async with asyncio.timeout(self._deadline):
                reply = await client.messages.create(
                    model=self._model,
                    max_tokens=self._max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": content}],
                )
        except TimeoutError as error:
            raise ProviderError(
                ServiceKind.TRANSLATION,
                f"the {job} took longer than {self._deadline:.0f} s",
            ) from error
        except Exception as error:
            raise ProviderError(ServiceKind.TRANSLATION, f"{job} failed: {error}") from error
        return _verify(text_of(reply), job)

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "the text desk is closed")

    def _acquire(self) -> Any:
        if self._client is None:
            self._client = build_client(timeout=self._timeout, service=ServiceKind.TRANSLATION)
        return self._client


def _verify(reply: str, job: str) -> str:
    """Refuse a reply that is the endpoint talking about itself.

    The user copies what appears here into a document or reads it out loud, so a
    fluent non-answer is the one failure they would not notice.
    """
    cleaned = reply.strip()
    if not cleaned:
        raise ProviderError(ServiceKind.TRANSLATION, "the model returned nothing")
    if is_persona(cleaned):
        logger.warning("The %s was replaced by an assistant persona: %s", job, cleaned[:80])
        raise ProviderError(ServiceKind.TRANSLATION, "the endpoint answered as an assistant")
    return cleaned
