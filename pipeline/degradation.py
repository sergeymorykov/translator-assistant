"""Graceful degradation policy.

Implements the "every module must fail independently" rule from
ARCHITECTURE.md: a failing service narrows what the application can do, but
never stops it.

A pure decision module with no subscriptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto, unique

from core.models.health import ServiceHealth, ServiceKind


@unique
class Fallback(Enum):
    """What the pipeline should do instead of the failed step."""

    SHOW_ORIGINAL_TEXT = auto()
    """Translation is down: display the recognized text as it was heard."""

    DISABLE_PROMPTER = auto()
    """Synthesis is down: keep showing the English text, stay silent."""

    CANCEL_PLAYBACK = auto()
    """Playback failed: stop the current phrase, keep both pipelines alive."""

    SKIP_UTTERANCE = auto()
    """Recognition is down: this utterance is lost, the pipeline keeps running."""


@dataclass(frozen=True, slots=True)
class Decision:
    """Outcome of applying the policy to one failure."""

    fallback: Fallback
    health: ServiceHealth
    degraded: bool
    detail: str


_FALLBACKS: dict[ServiceKind, Fallback] = {
    ServiceKind.TRANSLATION: Fallback.SHOW_ORIGINAL_TEXT,
    ServiceKind.TTS: Fallback.DISABLE_PROMPTER,
    ServiceKind.PLAYBACK: Fallback.CANCEL_PLAYBACK,
    ServiceKind.STT: Fallback.SKIP_UTTERANCE,
    ServiceKind.CAPTURE: Fallback.SKIP_UTTERANCE,
}


class DegradationPolicy:
    """Maps a service failure to the behaviour the pipeline falls back to."""

    __slots__ = ("_health",)

    def __init__(self) -> None:
        self._health: dict[ServiceKind, ServiceHealth] = dict.fromkeys(
            ServiceKind, ServiceHealth.HEALTHY
        )

    def health_of(self, service: ServiceKind) -> ServiceHealth:
        """Last known health of a service."""
        return self._health[service]

    def is_usable(self, service: ServiceKind) -> bool:
        """Whether the pipeline may still call the service."""
        return self._health[service].is_usable

    def on_failure(self, service: ServiceKind, detail: str, *, fatal: bool = False) -> Decision:
        """Record a failure and return the fallback to apply."""
        health = ServiceHealth.UNAVAILABLE if fatal else ServiceHealth.DEGRADED
        self._health[service] = health
        return Decision(
            fallback=_FALLBACKS[service],
            health=health,
            degraded=True,
            detail=detail,
        )

    def on_success(self, service: ServiceKind) -> bool:
        """Record a success. Returns True when the service just recovered."""
        recovered = self._health[service] is not ServiceHealth.HEALTHY
        self._health[service] = ServiceHealth.HEALTHY
        return recovered

    @property
    def all_healthy(self) -> bool:
        """True when no service is currently degraded."""
        return all(health is ServiceHealth.HEALTHY for health in self._health.values())
