"""Service health models supporting the "every module must fail independently" rule."""

from __future__ import annotations

from enum import StrEnum, unique


@unique
class ServiceKind(StrEnum):
    """Replaceable services whose availability the application tracks."""

    CAPTURE = "capture"
    STT = "stt"
    TRANSLATION = "translation"
    TTS = "tts"
    PLAYBACK = "playback"


@unique
class ServiceHealth(StrEnum):
    """Availability of a single service."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"

    @property
    def is_usable(self) -> bool:
        """Whether the pipeline may still call the service."""
        return self is not ServiceHealth.UNAVAILABLE
