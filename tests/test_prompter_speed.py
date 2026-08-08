"""The prompter tempo, from the user's intent to the synthesis call."""

from __future__ import annotations

import asyncio
import math
from typing import cast

import pytest

from config import settings
from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.prompter import (
    PlaybackCancelled,
    PrompterReplayRequested,
    PrompterSpeedChanged,
    SpeechAudioChunkReady,
)
from core.events.ui import PrompterSpeedRequested
from core.models.enums import Language
from pipeline.controller import PipelineController
from pipeline.prompter_session import clamp_speed
from services.stt import MockSpeechToTextProvider
from services.translation import MockTranslationProvider
from services.tts import MockTextToSpeechProvider
from tests.conftest import SignalSpy, make_frame, record_all
from tests.harness import Harness, speak_into
from ui.event_bridge import EventBridge


def _request(speed: float) -> PrompterSpeedRequested:
    return PrompterSpeedRequested(pipeline=PipelineId.OUTBOUND, speed=speed)


# -- the range a voice stays intelligible in --------------------------------


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (1.0, 1.0),
        (0.75, 0.75),
        (settings.PROMPTER_MAX_SPEED + 5.0, settings.PROMPTER_MAX_SPEED),
        (0.01, settings.PROMPTER_MIN_SPEED),
        (-3.0, settings.PROMPTER_MIN_SPEED),
    ],
)
def test_the_tempo_is_kept_inside_the_usable_range(requested: float, expected: float) -> None:
    assert clamp_speed(requested) == pytest.approx(expected)


def test_a_value_that_is_not_a_number_falls_back_to_the_default() -> None:
    """NaN would survive every later comparison and silently poison the tempo."""
    assert clamp_speed(math.nan) == pytest.approx(settings.PROMPTER_SPEED)
    assert clamp_speed(math.inf) == pytest.approx(settings.PROMPTER_SPEED)


# -- the intent reaches the voice ------------------------------------------


async def test_the_prompter_starts_at_the_configured_tempo(harness: Harness) -> None:
    assert harness.controller.prompter_speed == pytest.approx(settings.PROMPTER_SPEED)


async def test_the_requested_tempo_reaches_the_voice(harness: Harness) -> None:
    harness.bus.publish(_request(0.75))
    await harness.bus.drain()

    await speak_into(harness, PipelineId.OUTBOUND, "как дела")

    assert harness.tts.last_speed == pytest.approx(0.75)


async def test_an_impossible_tempo_reaches_the_voice_clamped(harness: Harness) -> None:
    """The provider would reject a nonsensical speed; it never sees one."""
    harness.bus.publish(_request(99.0))
    await harness.bus.drain()

    await speak_into(harness, PipelineId.OUTBOUND, "как дела")

    assert harness.tts.last_speed == pytest.approx(settings.PROMPTER_MAX_SPEED)


async def test_the_applied_tempo_is_published(harness: Harness) -> None:
    """The interface must show what will be heard, not what was asked for."""
    harness.bus.publish(_request(settings.PROMPTER_MAX_SPEED + 1.0))
    await harness.bus.drain()

    changed = cast(list[PrompterSpeedChanged], harness.listener.of(PrompterSpeedChanged))

    assert len(changed) == 1
    assert changed[0].speed == pytest.approx(settings.PROMPTER_MAX_SPEED)
    assert changed[0].pipeline is PipelineId.OUTBOUND


async def test_a_replay_uses_the_current_tempo(harness: Harness) -> None:
    """Slowing the voice down is exactly why a user asks to hear it again."""
    await speak_into(harness, PipelineId.OUTBOUND, "повтори это")
    harness.bus.publish(_request(0.5))
    await harness.bus.drain()

    harness.bus.publish(
        PrompterReplayRequested(
            correlation_id=new_correlation_id(), pipeline=PipelineId.OUTBOUND
        )
    )
    await harness.bus.drain()

    assert harness.tts.last_speed == pytest.approx(0.5)


async def test_the_tempo_survives_the_next_utterance(harness: Harness) -> None:
    harness.bus.publish(_request(1.25))
    await harness.bus.drain()

    await speak_into(harness, PipelineId.OUTBOUND, "первая фраза")
    await speak_into(harness, PipelineId.OUTBOUND, "вторая фраза")

    assert harness.tts.last_speed == pytest.approx(1.25)
    assert harness.controller.prompter_speed == pytest.approx(1.25)


async def test_changing_the_tempo_does_not_interrupt_the_phrase_being_heard(
    bus: EventBus,
) -> None:
    """Interrupting would cost the user what they are already listening to."""
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(
            Language.RU, transcripts=["длинная фраза для синтеза"]
        ),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(chunk_delay=0.01),
    )
    controller.attach()
    await controller.start()
    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )
    # Wait until audio is actually being heard, not merely queued for synthesis.
    while listener.count(SpeechAudioChunkReady) < 2:
        await asyncio.sleep(0.005)
        await bus.drain()

    bus.publish(_request(0.5))
    await bus.drain()
    heard = listener.count(SpeechAudioChunkReady)
    await asyncio.sleep(0.05)
    await bus.drain()

    assert listener.count(PlaybackCancelled) == 0, "the phrase must keep playing"
    assert listener.count(SpeechAudioChunkReady) > heard, "synthesis must carry on"
    assert controller.prompter_speed == pytest.approx(0.5), "the next phrase gets the new tempo"
    await controller.stop()
    controller.detach()


# -- the bridge tells the interface ----------------------------------------


async def test_the_bridge_reports_the_applied_tempo(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.prompter_speed_changed.connect(spy)

    bus.publish(PrompterSpeedChanged(pipeline=PipelineId.OUTBOUND, speed=0.85))
    await bus.drain()

    assert spy.last == (pytest.approx(0.85),)
