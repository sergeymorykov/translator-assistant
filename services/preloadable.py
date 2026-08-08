"""Providers with something heavy to load before the first utterance.

Recognition loads a Whisper model, local synthesis loads a voice; both take long
enough that the application must start without waiting for them and warm them up
afterwards. The protocol is structural, so a provider opts in simply by having
the method.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class PreloadableProvider(Protocol):
    """A provider that can be loaded and warmed up ahead of the first request.

    Optional: a provider that is ready immediately simply does not implement it.
    """

    async def preload(self) -> bool:
        """Load and warm up. False when the engine is unavailable."""
        ...
