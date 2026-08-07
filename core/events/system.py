"""Session, health and latency events."""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event, PipelineState
from core.models.health import ServiceHealth, ServiceKind
from core.models.latency import PipelineStage


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionStarted(Event):
    """Both pipelines have been requested to start."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionStopped(Event):
    """Both pipelines have been stopped."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineStateChanged(Event):
    """A pipeline moved to a new lifecycle state."""

    state: PipelineState
    previous_state: PipelineState


@dataclass(frozen=True, slots=True, kw_only=True)
class ErrorOccurred(Event):
    """A recoverable or fatal failure inside a single module.

    A recoverable error must never stop the application: the owning pipeline
    degrades and the other pipeline keeps running.
    """

    source: str
    message: str
    recoverable: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceHealthChanged(Event):
    """Availability of a replaceable service changed."""

    service: ServiceKind
    health: ServiceHealth
    detail: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class UtteranceCompleted(Event):
    """The pipeline finished everything it will do for this utterance.

    Published by the controller so that latency measurement does not have to
    guess where a pipeline ends: inbound ends after translation, outbound after
    playback, and either may end early when a service degrades.
    """

    succeeded: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class LatencyMeasured(Event):
    """Duration of one processing stage for one utterance."""

    stage: PipelineStage
    elapsed_ms: float


@dataclass(frozen=True, slots=True, kw_only=True)
class LatencyBudgetExceeded(Event):
    """End to end processing took longer than the configured budget."""

    total_ms: float
    budget_ms: float
    slowest_stage: PipelineStage
