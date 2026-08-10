"""Text desk protocol.

Two calls on one pasted passage: translate it, or say what it is about. Neither
streams, and for once that is not a compromise - the user pastes a text, looks
away and comes back to it. Half a translation cannot be read, and half a list of
the author's positions is worse than none, so there is nothing to show early.

The business logic never learns which engine is behind this.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from core.models.text_desk import TranslatedText


@runtime_checkable
class TextDeskProvider(Protocol):
    """Translates a text, or says what questions it deals with."""

    async def translate(self, text: str) -> TranslatedText:
        """The whole passage in the other language, in academic style.

        The direction is decided from the text and reported back with it: the
        user chose nothing, so they have to be able to see what was assumed.
        """
        ...

    async def analyze(self, text: str) -> str:
        """The questions the text deals with and the author's positions on them.

        In English, whatever the text is written in, and simple enough to be
        read out loud to somebody who has not seen the text.
        """
        ...

    async def aclose(self) -> None:
        """Release the underlying connection."""
        ...
