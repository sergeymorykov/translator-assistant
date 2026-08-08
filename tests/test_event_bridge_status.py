"""Bridge reporting: prompter playback, conversation log and status line."""

from __future__ import annotations

import pytest

from core.event_bus import EventBus
from core.events.base import PipelineId, new_correlation_id
from core.events.conversation import ConversationCleared, ConversationUpdated
from core.events.prompter import (
    PlaybackCancelled,
    PrompterEnabledChanged,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
)
from core.events.system import (
    ErrorOccurred,
    LatencyBudgetExceeded,
    LatencyMeasured,
    PipelineStateChanged,
    ServiceHealthChanged,
    SessionStarted,
    SessionStopped,
)
from core.models.conversation import ConversationTurn
from core.models.enums import Language, PipelineState, PlaybackStopReason, Speaker
from core.models.health import ServiceHealth, ServiceKind
from core.models.latency import PipelineStage
from tests.conftest import SignalSpy
from ui.event_bridge import EventBridge

# -- prompter --------------------------------------------------------------


async def test_playback_lifecycle_is_reported(bus: EventBus, bridge: EventBridge) -> None:
    started, finished = SignalSpy(), SignalSpy()
    bridge.playback_started.connect(started)
    bridge.playback_finished.connect(finished)

    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello there"))
    bus.publish(PrompterPlaybackFinished(pipeline=PipelineId.OUTBOUND, played_ms=1200.0))
    await bus.drain()

    assert started.last == ("hello there",)
    assert finished.last == (pytest.approx(1200.0),)


async def test_barge_in_reaches_the_interface(bus: EventBus, bridge: EventBridge) -> None:
    """The user should see why the prompt went silent."""
    spy = SignalSpy()
    bridge.playback_cancelled.connect(spy)

    bus.publish(
        PlaybackCancelled(
            pipeline=PipelineId.OUTBOUND,
            reason=PlaybackStopReason.BARGE_IN,
            played_ms=340.0,
        )
    )
    await bus.drain()

    assert spy.last == ("barge_in", pytest.approx(340.0))


async def test_prompter_state_is_reported_with_its_reason(
    bus: EventBus, bridge: EventBridge
) -> None:
    spy = SignalSpy()
    bridge.prompter_enabled_changed.connect(spy)

    bus.publish(
        PrompterEnabledChanged(
            pipeline=PipelineId.OUTBOUND, enabled=False, reason="speech synthesis unavailable"
        )
    )
    await bus.drain()

    assert spy.last == (False, "speech synthesis unavailable")


# -- conversation log ------------------------------------------------------


async def test_turns_reach_the_log(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.turn_recorded.connect(spy)
    turn = ConversationTurn(
        correlation_id=new_correlation_id(),
        speaker=Speaker.LOCAL,
        source_text="привет",
        translated_text="hello",
        source_language=Language.RU,
        target_language=Language.EN,
        confidence=0.9,
        created_at=0.0,
    )

    bus.publish(ConversationUpdated(pipeline=PipelineId.OUTBOUND, turn=turn))
    await bus.drain()

    assert spy.last == (turn,)


async def test_clearing_is_reported(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.conversation_cleared.connect(spy)

    bus.publish(ConversationCleared())
    await bus.drain()

    assert len(spy.calls) == 1


# -- status line -----------------------------------------------------------


async def test_session_state_toggles(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.session_running.connect(spy)

    bus.publish(SessionStarted())
    bus.publish(SessionStopped())
    await bus.drain()

    assert [call[0] for call in spy.calls] == [True, False]


async def test_pipeline_state_is_reported(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.pipeline_state_changed.connect(spy)

    bus.publish(
        PipelineStateChanged(
            pipeline=PipelineId.INBOUND,
            state=PipelineState.DEGRADED,
            previous_state=PipelineState.RUNNING,
        )
    )
    await bus.drain()

    assert spy.last == (PipelineId.INBOUND, PipelineState.DEGRADED)


async def test_service_health_is_reported(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.service_health_changed.connect(spy)

    bus.publish(
        ServiceHealthChanged(
            pipeline=PipelineId.OUTBOUND,
            service=ServiceKind.TTS,
            health=ServiceHealth.UNAVAILABLE,
            detail="no voice model",
        )
    )
    await bus.drain()

    assert spy.last == (ServiceKind.TTS, ServiceHealth.UNAVAILABLE, "no voice model")


async def test_latency_reaches_the_status_bar(bus: EventBus, bridge: EventBridge) -> None:
    measured, exceeded = SignalSpy(), SignalSpy()
    bridge.latency_measured.connect(measured)
    bridge.latency_exceeded.connect(exceeded)

    bus.publish(
        LatencyMeasured(
            pipeline=PipelineId.OUTBOUND, stage=PipelineStage.END_TO_END, elapsed_ms=1500.0
        )
    )
    bus.publish(
        LatencyBudgetExceeded(
            pipeline=PipelineId.OUTBOUND,
            total_ms=2400.0,
            budget_ms=2000.0,
            slowest_stage=PipelineStage.TTS,
        )
    )
    await bus.drain()

    assert measured.last == (PipelineStage.END_TO_END, pytest.approx(1500.0))
    assert exceeded.last == (pytest.approx(2400.0), PipelineStage.TTS)


async def test_errors_are_surfaced(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.error_occurred.connect(spy)

    bus.publish(ErrorOccurred(source="translation", message="timeout"))
    await bus.drain()

    assert spy.last == ("translation", "timeout")
