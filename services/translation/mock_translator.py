"""Deterministic translation provider.

Used for tests and for running the application without an API key. The
transformation is reversible, so a test can assert that a phrase survived both
pipelines unchanged.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from core.models.conversation import ConversationWindow
from core.models.enums import Language
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError

_MARKER = "<{code}>"


class MockTranslationProvider:
    """Prefixes the text with the target language marker and streams it."""

    def __init__(
        self,
        *,
        chunk_delay: float = 0.0,
        available: bool = True,
    ) -> None:
        self._chunk_delay = chunk_delay
        self._available = available
        self._closed = False
        self.last_context: ConversationWindow = ConversationWindow()

    def set_available(self, available: bool) -> None:
        """Simulate the translation backend going down or recovering."""
        self._available = available

    async def translate(
        self,
        text: str,
        *,
        source_language: Language,
        target_language: Language,
        context: ConversationWindow,
    ) -> AsyncIterator[str]:
        """Stream the translation word by word."""
        self._guard()
        self.last_context = context
        translated = translate_text(text, target_language)
        for index, word in enumerate(translated.split()):
            if self._chunk_delay:
                await asyncio.sleep(self._chunk_delay)
            yield word if index == 0 else f" {word}"

    async def aclose(self) -> None:
        """Mark the provider as closed."""
        self._closed = True

    def _guard(self) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "provider is closed")
        if not self._available:
            raise ProviderUnavailableError(
                ServiceKind.TRANSLATION, "translation backend is offline"
            )


def translate_text(text: str, target_language: Language) -> str:
    """Deterministic, reversible transformation used by the mock."""
    return f"{_MARKER.format(code=target_language.value)} {strip_marker(text)}"


def strip_marker(text: str) -> str:
    """Remove a language marker added by :func:`translate_text`."""
    stripped = text.strip()
    for language in Language:
        marker = _MARKER.format(code=language.value)
        if stripped.startswith(marker):
            return stripped[len(marker) :].strip()
    return stripped
