"""Deterministic text desk.

For tests and for exercising the window without an endpoint. It does the same
shape of work as the real one - detects the direction, marks the language,
answers in the layout the interface expects - so the wiring can be tested
without asking anybody to judge a translation.
"""

from __future__ import annotations

import asyncio

from core.models.health import ServiceKind
from core.models.text_desk import TranslatedText
from services.errors import ProviderUnavailableError
from services.text_desk.direction import detect_source

_MARKER = "<{code}>"


class MockTextDesk:
    """Marks the text with the target language instead of translating it."""

    def __init__(self, *, delay: float = 0.0, available: bool = True) -> None:
        self._delay = delay
        self._available = available
        self._closed = False
        self.last_text = ""

    def set_available(self, available: bool) -> None:
        """Simulate the endpoint going down or recovering."""
        self._available = available

    async def translate(self, text: str) -> TranslatedText:
        """The text with a language marker, in the detected direction."""
        await self._work(text)
        source = detect_source(text)
        target = source.opposite
        return TranslatedText(
            text=f"{_MARKER.format(code=target.value)} {text.strip()}",
            source=source,
            target=target,
        )

    async def analyze(self, text: str) -> str:
        """A fixed answer in the layout the real prompt asks for."""
        await self._work(text)
        words = len(text.split())
        return (
            "What the text is about:\n"
            f"- a text of {words} word(s)\n\n"
            "What the author says:\n"
            "- nothing; this is the mock text desk"
        )

    async def aclose(self) -> None:
        """Mark the desk as closed."""
        self._closed = True

    async def _work(self, text: str) -> None:
        if self._closed:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "the text desk is closed")
        if not self._available:
            raise ProviderUnavailableError(ServiceKind.TRANSLATION, "the endpoint is offline")
        self.last_text = text
        if self._delay:
            await asyncio.sleep(self._delay)
