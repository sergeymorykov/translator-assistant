"""Barge-in policy: remote speech always wins over the prompter."""

from __future__ import annotations

from core.models.enums import PipelineId, PlaybackStopReason
from pipeline.barge_in import BargeInPolicy


def playing_policy() -> BargeInPolicy:
    """A policy with playback already in progress."""
    policy = BargeInPolicy()
    policy.playback_started()
    return policy


def test_inbound_speech_interrupts_playback() -> None:
    policy = playing_policy()
    assert policy.on_speech_started(PipelineId.INBOUND) is PlaybackStopReason.BARGE_IN


def test_no_interruption_when_nothing_is_playing() -> None:
    policy = BargeInPolicy()
    assert policy.on_speech_started(PipelineId.INBOUND) is None


def test_outbound_speech_does_not_interrupt() -> None:
    """The user talking over their own prompt is the whole point of a prompter."""
    policy = playing_policy()
    assert policy.on_speech_started(PipelineId.OUTBOUND) is None
    assert policy.is_playing


def test_global_events_do_not_interrupt() -> None:
    policy = playing_policy()
    assert policy.on_speech_started(None) is None


def test_repeated_speech_requests_stop_once() -> None:
    """A burst of VAD events must not produce a storm of stop requests."""
    policy = playing_policy()
    assert policy.on_speech_started(PipelineId.INBOUND) is PlaybackStopReason.BARGE_IN
    assert policy.on_speech_started(PipelineId.INBOUND) is None
    assert policy.on_speech_started(PipelineId.INBOUND) is None


def test_policy_rearms_after_playback_ends() -> None:
    policy = playing_policy()
    policy.on_speech_started(PipelineId.INBOUND)
    policy.playback_ended()
    assert not policy.is_playing

    policy.playback_started()
    assert policy.on_speech_started(PipelineId.INBOUND) is PlaybackStopReason.BARGE_IN


def test_playback_state_tracks_start_and_end() -> None:
    policy = BargeInPolicy()
    idle = policy.is_playing
    policy.playback_started()
    playing = policy.is_playing
    policy.playback_ended()
    stopped = policy.is_playing
    assert (idle, playing, stopped) == (False, True, False)
