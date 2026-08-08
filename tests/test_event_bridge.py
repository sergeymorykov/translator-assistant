"""Bridge routing: which panel each pipeline's events end up in.

The bridge is the only UI object subscribed to the bus, so it is tested alone,
without any widgets.
"""

from __future__ import annotations

import pytest

from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.stt import TranscriptFinalized, TranscriptPartial
from core.events.translation import (
    TranslationCompleted,
    TranslationPartial,
    TranslationSkipped,
)
from core.models.enums import Language
from tests.conftest import SignalSpy
from ui.event_bridge import EventBridge


def transcript(pipeline: PipelineId, text: str, confidence: float) -> TranscriptFinalized:
    """Build a final transcript for one pipeline."""
    return TranscriptFinalized(
        pipeline=pipeline,
        text=text,
        language=pipeline.source_language,
        confidence=confidence,
        duration_ms=500.0,
    )


def completed(pipeline: PipelineId, source: str, translated: str) -> TranslationCompleted:
    """Build a completed translation for one pipeline."""
    return TranslationCompleted(
        pipeline=pipeline,
        source_text=source,
        translated_text=translated,
        source_language=pipeline.source_language,
        target_language=pipeline.target_language,
    )


async def test_remote_speech_goes_to_the_remote_panel(bus: EventBus, bridge: EventBridge) -> None:
    spy, wrong = SignalSpy(), SignalSpy()
    bridge.remote_heard.connect(spy)
    bridge.local_heard.connect(wrong)

    bus.publish(transcript(PipelineId.INBOUND, "how are you", 0.82))
    await bus.drain()

    assert spy.last == ("how are you", pytest.approx(0.82))
    assert not wrong.calls


async def test_local_speech_goes_to_the_prompter_panel(bus: EventBus, bridge: EventBridge) -> None:
    spy, wrong = SignalSpy(), SignalSpy()
    bridge.local_heard.connect(spy)
    bridge.remote_heard.connect(wrong)

    bus.publish(transcript(PipelineId.OUTBOUND, "как дела", 0.91))
    await bus.drain()

    assert spy.last == ("как дела", pytest.approx(0.91))
    assert not wrong.calls


async def test_partial_transcripts_are_forwarded(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.remote_heard.connect(spy)

    bus.publish(
        TranscriptPartial(
            pipeline=PipelineId.INBOUND, text="how", language=Language.EN, confidence=0.5
        )
    )
    await bus.drain()

    assert spy.last == ("how", pytest.approx(0.5))


async def test_inbound_translation_becomes_the_russian_text(
    bus: EventBus, bridge: EventBridge
) -> None:
    spy, prompt = SignalSpy(), SignalSpy()
    bridge.remote_understood.connect(spy)
    bridge.prompt_ready.connect(prompt)

    bus.publish(completed(PipelineId.INBOUND, "hello", "привет"))
    await bus.drain()

    assert spy.last == ("привет",)
    assert not prompt.calls, "the prompter must not react to inbound translations"


async def test_outbound_translation_becomes_the_prompt(bus: EventBus, bridge: EventBridge) -> None:
    spy, remote = SignalSpy(), SignalSpy()
    bridge.prompt_ready.connect(spy)
    bridge.remote_understood.connect(remote)

    bus.publish(completed(PipelineId.OUTBOUND, "привет", "hello"))
    await bus.drain()

    assert spy.last == ("hello",)
    assert not remote.calls


async def test_streaming_translation_is_separate_from_the_final_text(
    bus: EventBus, bridge: EventBridge
) -> None:
    streaming, final = SignalSpy(), SignalSpy()
    bridge.prompt_streaming.connect(streaming)
    bridge.prompt_ready.connect(final)

    bus.publish(
        TranslationPartial(pipeline=PipelineId.OUTBOUND, text_delta="hel", text_so_far="hel")
    )
    await bus.drain()

    assert streaming.last == ("hel",)
    assert not final.calls


async def test_skipped_translation_still_shows_something(
    bus: EventBus, bridge: EventBridge
) -> None:
    """Degraded mode must not leave the panel empty."""
    spy = SignalSpy()
    bridge.remote_understood.connect(spy)

    bus.publish(
        TranslationSkipped(
            pipeline=PipelineId.INBOUND,
            source_text="the original words",
            source_language=Language.EN,
            reason="backend offline",
        )
    )
    await bus.drain()

    assert spy.last == ("the original words",)


async def test_detach_stops_delivery(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.remote_understood.connect(spy)
    bridge.detach()

    bus.publish(completed(PipelineId.INBOUND, "hello", "привет"))
    await bus.drain()

    assert not spy.calls
