"""Event contracts, including the ones that protect the prompter from misuse."""

from __future__ import annotations

import dataclasses
from typing import get_args, get_type_hints

import pytest

from core.events.audio import UtteranceCaptured
from core.events.base import Event, new_correlation_id
from core.events.prompter import PrompterPlaybackRequested
from core.events.stt import TranscriptFinalized
from core.events.system import SessionStarted
from core.models.enums import AudioDeviceRole, Language, PipelineId, Speaker
from tests.conftest import make_frame


def test_events_are_immutable() -> None:
    event = SessionStarted()
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.pipeline = PipelineId.INBOUND  # type: ignore[misc]


def test_correlation_id_survives_the_pipeline() -> None:
    """One utterance keeps one id from capture to the final transcript."""
    correlation_id = new_correlation_id()
    captured = UtteranceCaptured(
        correlation_id=correlation_id, pipeline=PipelineId.OUTBOUND, frame=make_frame()
    )
    finalized = TranscriptFinalized(
        correlation_id=captured.correlation_id,
        pipeline=captured.pipeline,
        text="привет",
        language=Language.RU,
        confidence=0.9,
        duration_ms=1000.0,
    )
    assert finalized.correlation_id == correlation_id


def test_speaker_is_derived_from_pipeline() -> None:
    """Stored separately the two could disagree; derived they cannot."""
    inbound = SessionStarted(pipeline=PipelineId.INBOUND)
    outbound = SessionStarted(pipeline=PipelineId.OUTBOUND)
    assert inbound.speaker is Speaker.REMOTE
    assert outbound.speaker is Speaker.LOCAL


def test_global_events_have_no_speaker() -> None:
    event = SessionStarted()
    assert event.is_global
    assert event.speaker is None


def test_created_at_is_monotonic() -> None:
    first = SessionStarted()
    second = SessionStarted()
    assert second.created_at >= first.created_at


def test_prompter_playback_targets_headphones_only() -> None:
    """The type system, not a convention, keeps synthesis out of the meeting."""
    hints = get_type_hints(PrompterPlaybackRequested, include_extras=True)
    assert get_args(hints["target"]) == (AudioDeviceRole.MONITOR_OUTPUT,)
    assert PrompterPlaybackRequested(text="hi").target is AudioDeviceRole.MONITOR_OUTPUT


def test_no_virtual_microphone_role_exists() -> None:
    """There must be no way to address audio towards the other participant."""
    roles = {role.value for role in AudioDeviceRole}
    assert roles == {"microphone", "system_loopback", "monitor_output"}
    assert not any("virtual" in role or "cable" in role for role in roles)


def test_pipeline_language_directions() -> None:
    assert PipelineId.INBOUND.source_language is Language.EN
    assert PipelineId.INBOUND.target_language is Language.RU
    assert PipelineId.OUTBOUND.source_language is Language.RU
    assert PipelineId.OUTBOUND.target_language is Language.EN


def test_only_outbound_uses_the_prompter() -> None:
    assert PipelineId.OUTBOUND.uses_prompter
    assert not PipelineId.INBOUND.uses_prompter


def test_capture_roles_match_pipelines() -> None:
    assert PipelineId.INBOUND.capture_role is AudioDeviceRole.SYSTEM_LOOPBACK
    assert PipelineId.OUTBOUND.capture_role is AudioDeviceRole.MICROPHONE


def test_every_event_type_derives_from_event() -> None:
    assert issubclass(TranscriptFinalized, Event)
    assert issubclass(PrompterPlaybackRequested, Event)
