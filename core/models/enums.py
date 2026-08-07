"""Domain enumerations shared by events, services and the pipeline controller.

They live in one module so that events and pipeline policies can both depend on
them without importing each other.
"""

from __future__ import annotations

from enum import Enum, StrEnum, unique


@unique
class Language(StrEnum):
    """Languages handled by the application."""

    RU = "ru"
    EN = "en"

    @property
    def opposite(self) -> Language:
        """The other language of the RU/EN pair."""
        return Language.EN if self is Language.RU else Language.RU


@unique
class Speaker(StrEnum):
    """Who produced an utterance."""

    LOCAL = "local"
    REMOTE = "remote"


@unique
class AudioDeviceRole(StrEnum):
    """Roles an audio device can play.

    There is deliberately no role for a virtual microphone: synthesized speech
    must never be routed towards the meeting.
    """

    MICROPHONE = "microphone"
    SYSTEM_LOOPBACK = "system_loopback"
    MONITOR_OUTPUT = "monitor_output"


@unique
class PipelineId(StrEnum):
    """The two independent processing pipelines."""

    INBOUND = "inbound"
    OUTBOUND = "outbound"

    @property
    def speaker(self) -> Speaker:
        """Who speaks in this pipeline."""
        return Speaker.REMOTE if self is PipelineId.INBOUND else Speaker.LOCAL

    @property
    def source_language(self) -> Language:
        """Language spoken into this pipeline."""
        return Language.EN if self is PipelineId.INBOUND else Language.RU

    @property
    def target_language(self) -> Language:
        """Language produced by this pipeline."""
        return self.source_language.opposite

    @property
    def capture_role(self) -> AudioDeviceRole:
        """Audio device this pipeline captures from."""
        return (
            AudioDeviceRole.SYSTEM_LOOPBACK
            if self is PipelineId.INBOUND
            else AudioDeviceRole.MICROPHONE
        )

    @property
    def uses_prompter(self) -> bool:
        """Only the outbound pipeline synthesizes speech."""
        return self is PipelineId.OUTBOUND


@unique
class PipelineState(Enum):
    """Lifecycle state of a single pipeline."""

    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    DEGRADED = "degraded"
    STOPPING = "stopping"
    STOPPED = "stopped"


@unique
class PlaybackStopReason(StrEnum):
    """Why prompter playback was stopped."""

    USER = "user"
    BARGE_IN = "barge_in"
    SHUTDOWN = "shutdown"
    ERROR = "error"
