"""Translation protocol.

Translation is streaming and always context aware: the preceding turns are
required to resolve pronouns, abbreviations and terminology.

The application has exactly one style (Academic Student), so there is no style
parameter anywhere in this protocol.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from core.models.conversation import ConversationWindow
from core.models.enums import Language


@runtime_checkable
class TranslationProvider(Protocol):
    """Translates one utterance between Russian and English."""

    def translate(
        self,
        text: str,
        *,
        source_language: Language,
        target_language: Language,
        context: ConversationWindow,
    ) -> AsyncIterator[str]:
        """Stream translated text deltas, in order."""
        ...

    async def aclose(self) -> None:
        """Release the underlying client."""
        ...
