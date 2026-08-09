"""Translation with Claude.

Streams the translation so the English prompt appears while it is still being
written, rather than after the whole sentence is ready.

The preceding turns of the conversation are sent as context: without them a
model cannot resolve pronouns, abbreviations or terminology, which is the whole
reason ConversationMemory exists.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from config import credentials, settings
from config.prompts import ACADEMIC_TRANSLATION_PROMPT
from core.models.conversation import ConversationWindow
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderError, ProviderUnavailableError

logger = logging.getLogger(__name__)

_LANGUAGE_NAMES = {Language.RU: "Russian", Language.EN: "English"}

_HIJACK_MARKERS = (
    "i can't discuss",
    "i cannot discuss",
    "i'm kiro",
    "i am kiro",
    "i'm an ai assistant",
    "i cannot help with",
)
"""Phrases that mean the reply is not a translation.

An endpoint that injects its own system prompt can make the model answer as
that persona instead of translating. Treating such a reply as a translation
would put nonsense on screen and into the conversation memory, so it is
reported as a provider failure and the pipeline shows the original text.
"""


class ClaudeTranslationProvider:
    """Translates one utterance between Russian and English."""

    def __init__(
        self,
        *,
        model: str = settings.TRANSLATION_MODEL,
        max_tokens: int = settings.TRANSLATION_MAX_TOKENS,
        timeout: float = settings.TRANSLATION_TIMEOUT_S,
        deadline: float = settings.TRANSLATION_DEADLINE_S,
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
        """Build the client before the first phrase needs it.

        Importing the vendor package and constructing the client take over two
        seconds here, all of it synchronous. Left until the first translation it
        happens on the event loop and freezes the whole interface - the clock,
        the log and the buttons - right when the user has started talking.
        """
        try:
            await asyncio.to_thread(self._acquire)
        except ProviderError as error:
            logger.warning("Translation unavailable: %s", error.message)
            return False
        return True

    async def translate(
        self,
        text: str,
        *,
        source_language: Language,
        target_language: Language,
        context: ConversationWindow,
    ) -> AsyncIterator[str]:
        """Stream translated text deltas, in order."""
        self._guard()
        client = self._acquire()
        request = _user_prompt(text, target_language, context)
        parts: list[str] = []
        started = time.perf_counter()
        try:
            async with client.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=_system_prompt(source_language, target_language),
                messages=[{"role": "user", "content": request}],
            ) as stream:
                async for delta in stream.text_stream:
                    self._check_deadline(started)
                    parts.append(delta)
                    yield delta
        except ProviderError:
            raise
        except Exception as error:
            raise ProviderError(ServiceKind.TRANSLATION, f"translation failed: {error}") from error
        _verify(text, "".join(parts))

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

    def _check_deadline(self, started: float) -> None:
        """Give up on a reply that is taking longer than it is worth.

        The client's own timeout bounds the gap between reads, not the length of
        the whole reply, so a stream that keeps trickling can run for as long as
        it likes; one was measured here at 32 s. Checking as each piece arrives
        needs no cancellation of anything, which is what makes it safe to do
        from inside a generator the consumer drives.
        """
        elapsed = time.perf_counter() - started
        if elapsed > self._deadline:
            raise ProviderError(
                ServiceKind.TRANSLATION,
                f"the translation took longer than {self._deadline:.0f} s",
            )

    def _acquire(self) -> Any:
        """Build the client on first use, so a missing key is a runtime failure."""
        if self._client is not None:
            return self._client
        try:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(
                base_url=credentials.base_url(),
                api_key=credentials.api_key(),
                timeout=self._timeout,
                max_retries=1,
            )
        except credentials.MissingCredentialError as error:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, str(error)) from error
        except Exception as error:
            raise ProviderUnavailableError(
                ServiceKind.TRANSLATION, f"translation client unavailable: {error}"
            ) from error
        return self._client


def _system_prompt(source: Language, target: Language) -> str:
    """The single Academic Student style, plus this utterance's direction."""
    return (
        f"{ACADEMIC_TRANSLATION_PROMPT}\n\n"
        f"Translate from {_LANGUAGE_NAMES[source]} into {_LANGUAGE_NAMES[target]}.\n"
        "Reply with the translation and nothing else: no preamble, no notes, "
        "no quotation marks around it."
    )


def _user_prompt(text: str, target: Language, context: ConversationWindow) -> str:
    """The utterance, preceded by the conversation so far."""
    if context.is_empty:
        return f"Translate into {_LANGUAGE_NAMES[target]}:\n{text}"
    return (
        "Earlier in this conversation (for context only - do not translate it):\n"
        f"{context.as_transcript()}\n\n"
        f"Now translate this into {_LANGUAGE_NAMES[target]}:\n{text}"
    )


def _verify(source: str, translated: str) -> None:
    """Reject replies that are not translations."""
    cleaned = translated.strip()
    if not cleaned:
        raise ProviderError(ServiceKind.TRANSLATION, "the model returned nothing")
    lowered = cleaned.lower()
    for marker in _HIJACK_MARKERS:
        if marker in lowered:
            logger.warning("Translation replaced by an assistant persona: %s", cleaned[:80])
            raise ProviderError(
                ServiceKind.TRANSLATION,
                "the endpoint answered as an assistant instead of translating",
            )
