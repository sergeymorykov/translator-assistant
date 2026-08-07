"""Reporting of provider failures.

One place that turns a :class:`ProviderError` into the events the rest of the
application reacts to, so that every stage degrades the same way.
"""

from __future__ import annotations

import logging
from uuid import UUID

from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.logging_setup import log_context
from core.models.health import ServiceKind
from pipeline.degradation import DegradationPolicy
from services.errors import ProviderError

logger = logging.getLogger(__name__)


class FailureReporter:
    """Records a failure in the policy and announces it on the bus."""

    __slots__ = ("_bus", "_degradation")

    def __init__(self, bus: EventBus, degradation: DegradationPolicy) -> None:
        self._bus = bus
        self._degradation = degradation

    def report(
        self,
        service: ServiceKind,
        error: ProviderError,
        *,
        correlation_id: UUID,
        pipeline: PipelineId,
    ) -> None:
        """Degrade the service and tell the application what is unavailable."""
        decision = self._degradation.on_failure(service, error.message)
        context = log_context(pipeline=pipeline, correlation_id=correlation_id)
        logger.warning("%s degraded: %s", service.value, error.message, extra=context)
        self._bus.publish(
            ServiceHealthChanged(
                correlation_id=correlation_id,
                pipeline=pipeline,
                service=service,
                health=decision.health,
                detail=decision.detail,
            )
        )
        self._bus.publish(
            ErrorOccurred(
                correlation_id=correlation_id,
                pipeline=pipeline,
                source=service.value,
                message=error.message,
                recoverable=True,
            )
        )
