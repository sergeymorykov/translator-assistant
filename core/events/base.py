"""Base event type shared by every domain event.

Every event carries the pipeline it belongs to and a ``correlation_id`` that
follows one utterance from capture to playback; without it the end to end
latency budget cannot be measured.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from core.models.enums import (
    AudioDeviceRole,
    Language,
    PipelineId,
    PipelineState,
    PlaybackStopReason,
    Speaker,
)

__all__ = [
    "AudioDeviceRole",
    "Event",
    "Language",
    "PipelineId",
    "PipelineState",
    "PlaybackStopReason",
    "Speaker",
    "new_correlation_id",
]


def new_correlation_id() -> UUID:
    """Identifier of a single utterance travelling through a pipeline."""
    return uuid4()


@dataclass(frozen=True, slots=True, kw_only=True)
class Event:
    """Root of the event hierarchy.

    ``pipeline`` is ``None`` for application wide events such as session
    start/stop; those are delivered to every subscriber regardless of its filter.
    """

    correlation_id: UUID = field(default_factory=new_correlation_id)
    event_id: UUID = field(default_factory=uuid4)
    pipeline: PipelineId | None = None
    created_at: float = field(default_factory=time.perf_counter)

    @property
    def speaker(self) -> Speaker | None:
        """Who is speaking, derived from the pipeline.

        Derived rather than stored so that ``pipeline`` and ``speaker`` can never
        disagree.
        """
        return None if self.pipeline is None else self.pipeline.speaker

    @property
    def is_global(self) -> bool:
        """True for events that do not belong to a single pipeline."""
        return self.pipeline is None
