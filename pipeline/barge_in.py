"""Barge-in policy.

If the remote participant starts speaking while the prompter is playing, the
prompter must stop at once: the user needs to hear the other person, not a
pronunciation hint.

A pure decision module with no subscriptions, so the rule can be tested without
audio, without a bus and without asynchrony.
"""

from __future__ import annotations

from core.models.enums import PipelineId, PlaybackStopReason


class BargeInPolicy:
    """Decides when prompter playback must be interrupted."""

    __slots__ = ("_playing", "_stop_requested")

    def __init__(self) -> None:
        self._playing = False
        self._stop_requested = False

    @property
    def is_playing(self) -> bool:
        """Whether the prompter is currently audible."""
        return self._playing

    def playback_started(self) -> None:
        """Prompter playback began."""
        self._playing = True
        self._stop_requested = False

    def playback_ended(self) -> None:
        """Prompter playback finished or was cancelled."""
        self._playing = False
        self._stop_requested = False

    def on_speech_started(self, pipeline: PipelineId | None) -> PlaybackStopReason | None:
        """Reason to stop playback, or ``None`` to let it continue.

        Only inbound speech interrupts: the user talking over their own prompt
        is expected behaviour, since repeating the phrase aloud is the point.

        Idempotent - a burst of speech events yields one stop request.
        """
        if pipeline is not PipelineId.INBOUND:
            return None
        if not self._playing or self._stop_requested:
            return None
        self._stop_requested = True
        return PlaybackStopReason.BARGE_IN
