"""The lifecycle state of both pipelines, and announcing it.

Split out of the controller, which had grown past the length this project
allows. The state machine itself stays pure; this is the thin layer that keeps
one machine per pipeline, publishes every transition and turns service health
into the running-or-degraded distinction the interface shows.
"""

from __future__ import annotations

from uuid import UUID

from core.event_bus import EventBus
from core.events.base import PipelineId, new_correlation_id
from core.events.system import PipelineStateChanged, UtteranceCompleted
from core.models.enums import PipelineState
from pipeline.degradation import DegradationPolicy
from pipeline.state import PipelineStateMachine


class PipelineLifecycle:
    """Where each pipeline is in its life, and who has been told."""

    def __init__(self, bus: EventBus, degradation: DegradationPolicy) -> None:
        self._bus = bus
        self._degradation = degradation
        self._machines = {pipeline: PipelineStateMachine() for pipeline in PipelineId}

    def state_of(self, pipeline: PipelineId) -> PipelineState:
        """Current lifecycle state of one pipeline."""
        return self._machines[pipeline].state

    def is_active(self, pipeline: PipelineId) -> bool:
        """Whether the pipeline currently accepts utterances."""
        return self._machines[pipeline].is_active

    def is_settled(self, pipeline: PipelineId) -> bool:
        """Whether there is nothing left to stop."""
        return self._machines[pipeline].state in (PipelineState.IDLE, PipelineState.STOPPED)

    def transition(self, pipeline: PipelineId, target: PipelineState) -> None:
        """Move one pipeline and tell everyone that it moved."""
        previous = self._machines[pipeline].to(target)
        self._bus.publish(
            PipelineStateChanged(
                correlation_id=new_correlation_id(),
                pipeline=pipeline,
                state=target,
                previous_state=previous,
            )
        )

    def finish(self, correlation_id: UUID, pipeline: PipelineId, *, succeeded: bool) -> None:
        """Close off one utterance and reflect the health it left behind."""
        self._bus.publish(
            UtteranceCompleted(
                correlation_id=correlation_id, pipeline=pipeline, succeeded=succeeded
            )
        )
        self._sync(pipeline)

    def _sync(self, pipeline: PipelineId) -> None:
        """A pipeline is degraded exactly while some service it needs is."""
        if not self.is_active(pipeline):
            return
        target = PipelineState.RUNNING if self._degradation.all_healthy else PipelineState.DEGRADED
        if target is not self._machines[pipeline].state:
            self.transition(pipeline, target)
