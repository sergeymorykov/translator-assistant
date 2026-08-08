"""Voice prompter events. Outbound pipeline only.

The synthesized speech is a pronunciation aid for the user. It is played in the
headphones and is never routed towards the meeting, which is why
:class:`PrompterPlaybackRequested` accepts ``MONITOR_OUTPUT`` only.

There is deliberately no "whole audio ready" event: synthesis is streaming and
playback starts on the first chunk.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.events.base import AudioDeviceRole, Event, PlaybackStopReason
from core.models.audio import AudioFrame
from core.models.speech import WordMark


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterEnabledChanged(Event):
    """The prompter was switched on or off, by the user or by degradation."""

    enabled: bool
    reason: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterSpeedChanged(Event):
    """The tempo the prompter will actually speak at.

    Published rather than assumed: the requested value is clamped to the range
    the voices stay intelligible in, and the interface has to show the tempo the
    user will hear, not the one they asked for.
    """

    speed: float


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterPlaybackRequested(Event):
    """Ask the prompter to speak a phrase into the user headphones."""

    text: str
    target: Literal[AudioDeviceRole.MONITOR_OUTPUT] = AudioDeviceRole.MONITOR_OUTPUT


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeechSynthesisStarted(Event):
    """Synthesis of a phrase began."""

    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeechAudioChunkReady(Event):
    """One synthesized chunk; playback must start on the first one."""

    frame: AudioFrame


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeechSynthesisCompleted(Event):
    """Synthesis finished. Carries metadata only, never audio."""

    duration_ms: float
    chunk_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterPlaybackStarted(Event):
    """The first chunk reached the headphones."""

    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterWordSpoken(Event):
    """The word the prompter is pronouncing at this moment.

    Published on the clock of the audio, not of synthesis, which finishes long
    before the phrase is heard.
    """

    word: WordMark


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterPlaybackFinished(Event):
    """Playback completed normally."""

    played_ms: float


@dataclass(frozen=True, slots=True, kw_only=True)
class PrompterReplayRequested(Event):
    """The user asked to hear the last phrase again."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StopPlaybackRequested(Event):
    """Intent to stop playback."""

    reason: PlaybackStopReason


@dataclass(frozen=True, slots=True, kw_only=True)
class PlaybackCancelled(Event):
    """Playback actually stopped before finishing."""

    reason: PlaybackStopReason
    played_ms: float
