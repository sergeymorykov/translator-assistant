"""Degradation policy: every module must fail independently."""

from __future__ import annotations

from core.models.enums import PipelineState
from core.models.health import ServiceHealth, ServiceKind
from pipeline.degradation import DegradationPolicy, Fallback
from pipeline.state import PipelineStateMachine


def test_translation_failure_shows_the_original_text() -> None:
    policy = DegradationPolicy()
    decision = policy.on_failure(ServiceKind.TRANSLATION, "backend offline")
    assert decision.fallback is Fallback.SHOW_ORIGINAL_TEXT
    assert decision.health is ServiceHealth.DEGRADED


def test_tts_failure_disables_the_prompter_only() -> None:
    policy = DegradationPolicy()
    decision = policy.on_failure(ServiceKind.TTS, "voice model missing")
    assert decision.fallback is Fallback.DISABLE_PROMPTER
    assert policy.is_usable(ServiceKind.TRANSLATION), "translation must stay available"


def test_playback_failure_cancels_only_the_phrase() -> None:
    policy = DegradationPolicy()
    decision = policy.on_failure(ServiceKind.PLAYBACK, "device lost")
    assert decision.fallback is Fallback.CANCEL_PLAYBACK
    assert policy.is_usable(ServiceKind.STT)
    assert policy.is_usable(ServiceKind.TRANSLATION)


def test_stt_failure_skips_one_utterance() -> None:
    policy = DegradationPolicy()
    decision = policy.on_failure(ServiceKind.STT, "model not loaded")
    assert decision.fallback is Fallback.SKIP_UTTERANCE


def test_fatal_failure_marks_the_service_unavailable() -> None:
    policy = DegradationPolicy()
    decision = policy.on_failure(ServiceKind.TTS, "no api key", fatal=True)
    assert decision.health is ServiceHealth.UNAVAILABLE
    assert not policy.is_usable(ServiceKind.TTS)


def test_degraded_service_is_still_usable() -> None:
    """Degraded means "try again", unavailable means "stop calling it"."""
    policy = DegradationPolicy()
    policy.on_failure(ServiceKind.TRANSLATION, "timeout")
    assert policy.is_usable(ServiceKind.TRANSLATION)


def test_recovery_is_reported_once() -> None:
    policy = DegradationPolicy()
    policy.on_failure(ServiceKind.TRANSLATION, "timeout")
    assert policy.on_success(ServiceKind.TRANSLATION)
    assert not policy.on_success(ServiceKind.TRANSLATION)


def test_all_healthy_reflects_every_service() -> None:
    policy = DegradationPolicy()
    initially = policy.all_healthy
    policy.on_failure(ServiceKind.TTS, "down")
    after_failure = policy.all_healthy
    policy.on_success(ServiceKind.TTS)
    after_recovery = policy.all_healthy
    assert (initially, after_failure, after_recovery) == (True, False, True)


def test_state_machine_allows_the_lifecycle() -> None:
    machine = PipelineStateMachine()
    assert machine.state is PipelineState.IDLE
    machine.to(PipelineState.STARTING)
    machine.to(PipelineState.RUNNING)
    assert machine.is_active
    machine.to(PipelineState.DEGRADED)
    assert machine.is_active
    machine.to(PipelineState.RUNNING)
    machine.to(PipelineState.STOPPING)
    machine.to(PipelineState.STOPPED)
    assert not machine.is_active


def test_state_machine_rejects_impossible_transitions() -> None:
    machine = PipelineStateMachine()
    assert not machine.can(PipelineState.RUNNING)
