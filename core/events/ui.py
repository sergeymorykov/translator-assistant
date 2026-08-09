"""User intents published by the UI.

The UI only publishes intents and subscribes to results; it holds no business
logic and decides nothing on its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import AudioDeviceRole, Event
from core.models.audio import AudioDeviceInfo


@dataclass(frozen=True, slots=True, kw_only=True)
class StartSessionRequested(Event):
    """The user pressed start."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StopSessionRequested(Event):
    """The user pressed stop."""


@dataclass(frozen=True, slots=True, kw_only=True)
class MicrophoneMuteToggled(Event):
    """The user muted or unmuted the microphone."""

    muted: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class DeviceSelectionRequested(Event):
    """The user picked a device for a role."""

    role: AudioDeviceRole
    device: AudioDeviceInfo


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterToggleRequested(Event):
    """The user switched the voice prompter on or off."""

    enabled: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterSpeedRequested(Event):
    """The user asked the prompter to speak faster or slower."""

    speed: float


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerToggleRequested(Event):
    """The user switched suggested replies on or off.

    Translation of what the other participant said is unaffected: the two are
    separate offers, and only one of them puts words in the user's mouth.
    """

    enabled: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationClearRequested(Event):
    """The user asked to clear the conversation log."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationExportRequested(Event):
    """The user asked to save the conversation so far.

    An empty ``path`` means the usual place under a generated name, which is the
    one click a user wants in the middle of a meeting.
    """

    path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class SimulatedUtteranceRequested(Event):
    """Run a typed phrase through a pipeline as if it had been spoken.

    Lets the whole application be exercised before audio capture exists, and
    stays useful afterwards for reproducing a conversation without a meeting.
    """

    text: str
