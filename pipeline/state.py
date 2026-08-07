"""Pipeline state machine.

A pure module: it validates transitions and remembers the current state, but
never touches the bus. The controller owns all publishing.
"""

from __future__ import annotations

from core.models.enums import PipelineState

_ALLOWED: dict[PipelineState, frozenset[PipelineState]] = {
    PipelineState.IDLE: frozenset({PipelineState.STARTING}),
    PipelineState.STARTING: frozenset(
        {PipelineState.RUNNING, PipelineState.DEGRADED, PipelineState.STOPPING}
    ),
    PipelineState.RUNNING: frozenset({PipelineState.DEGRADED, PipelineState.STOPPING}),
    PipelineState.DEGRADED: frozenset({PipelineState.RUNNING, PipelineState.STOPPING}),
    PipelineState.STOPPING: frozenset({PipelineState.STOPPED}),
    PipelineState.STOPPED: frozenset({PipelineState.STARTING}),
}


class InvalidTransitionError(RuntimeError):
    """Raised when a transition is not part of the lifecycle."""

    def __init__(self, current: PipelineState, requested: PipelineState) -> None:
        super().__init__(f"cannot move from {current.value} to {requested.value}")
        self.current = current
        self.requested = requested


class PipelineStateMachine:
    """Lifecycle of a single pipeline."""

    __slots__ = ("_state",)

    def __init__(self, initial: PipelineState = PipelineState.IDLE) -> None:
        self._state = initial

    @property
    def state(self) -> PipelineState:
        """Current state."""
        return self._state

    @property
    def is_active(self) -> bool:
        """Whether the pipeline currently accepts utterances."""
        return self._state in (PipelineState.RUNNING, PipelineState.DEGRADED)

    def can(self, requested: PipelineState) -> bool:
        """Whether the transition is allowed."""
        return requested in _ALLOWED[self._state]

    def to(self, requested: PipelineState) -> PipelineState:
        """Perform the transition and return the previous state."""
        if not self.can(requested):
            raise InvalidTransitionError(self._state, requested)
        previous, self._state = self._state, requested
        return previous
