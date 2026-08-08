"""Test harness wiring a controller to mock providers and conversation memory."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.system import UtteranceCompleted
from core.models.enums import Language
from pipeline.controller import PipelineController
from services.conversation import ConversationMemory
from services.stt import MockSpeechToTextProvider
from services.translation import MockTranslationProvider
from services.tts import MockTextToSpeechProvider
from tests.conftest import Recorder, make_frame, record_all


@dataclass
class Harness:
    """Everything a controller test needs, wired together."""

    bus: EventBus
    controller: PipelineController
    inbound_stt: MockSpeechToTextProvider
    outbound_stt: MockSpeechToTextProvider
    translator: MockTranslationProvider
    tts: MockTextToSpeechProvider
    listener: Recorder
    memory: ConversationMemory

    async def shutdown(self) -> None:
        """Leave no running tasks behind."""
        await self.controller.stop()
        self.controller.detach()
        self.memory.stop()


TEST_MS_PER_CHARACTER = 4.0
"""How long a synthesized phrase takes to say, in tests.

Playback is paced by a real clock, so this is time a test genuinely waits
through. A realistic 60 ms per character would spend most of the suite listening
to a tone; the behaviour under test does not depend on the figure. A test that
does care - one that interrupts a phrase partway - sets its own.
"""


async def build_harness(
    bus: EventBus,
    *,
    chunk_delay: float = 0.001,
    ms_per_character: float = TEST_MS_PER_CHARACTER,
) -> Harness:
    """Start a controller with mock providers on the given bus."""
    inbound_stt = MockSpeechToTextProvider(Language.EN)
    outbound_stt = MockSpeechToTextProvider(Language.RU)
    translator = MockTranslationProvider()
    tts = MockTextToSpeechProvider(chunk_delay=chunk_delay, ms_per_character=ms_per_character)
    listener = record_all(bus)
    memory = ConversationMemory(bus, size=5)
    memory.start()
    controller = PipelineController(
        bus,
        inbound_stt=inbound_stt,
        outbound_stt=outbound_stt,
        translator=translator,
        tts=tts,
    )
    controller.attach()
    await controller.start()
    await bus.drain()
    return Harness(
        bus=bus,
        controller=controller,
        inbound_stt=inbound_stt,
        outbound_stt=outbound_stt,
        translator=translator,
        tts=tts,
        listener=listener,
        memory=memory,
    )


async def settle(harness: Harness, *, completed: int) -> None:
    """Wait until the pipeline queues finished, not just the bus queues.

    The controller processes utterances in its own tasks, so draining the bus
    alone would let a test assert on a half finished pipeline.
    """

    async def wait() -> None:
        while harness.listener.count(UtteranceCompleted) < completed:
            await asyncio.sleep(0)
            await harness.bus.drain()

    await asyncio.wait_for(wait(), timeout=10)
    await harness.bus.drain()


async def speak_into(harness: Harness, pipeline: PipelineId, text: str) -> None:
    """Feed one utterance into a pipeline and wait for it to be processed."""
    provider = harness.inbound_stt if pipeline is PipelineId.INBOUND else harness.outbound_stt
    expected = harness.listener.count(UtteranceCompleted) + 1
    provider.push(text)
    harness.bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(), pipeline=pipeline, frame=make_frame()
        )
    )
    await settle(harness, completed=expected)
