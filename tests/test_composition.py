"""Application assembly and the scripted input that drives it."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from app.composition import Application
from app.providers import build_providers
from core.events.base import PipelineId
from core.events.prompter import PrompterPlaybackFinished, SpeechAudioChunkReady
from core.events.system import LatencyMeasured, UtteranceCompleted
from core.events.translation import TranslationCompleted
from core.events.ui import SimulatedUtteranceRequested
from core.models.enums import PipelineState
from core.models.latency import PipelineStage
from services.translation import strip_marker
from tests.conftest import Recorder, record_all

pytestmark = pytest.mark.usefixtures("qt_app")


@dataclass
class Assembled:
    """An assembled application with every event recorded."""

    app: Application
    recorder: Recorder

    async def say(self, pipeline: PipelineId, text: str, *, done: int) -> None:
        """Type a phrase into a pipeline and wait until it is fully handled."""
        self.app.bus.publish(SimulatedUtteranceRequested(pipeline=pipeline, text=text))
        await asyncio.wait_for(self._until(done), timeout=10)
        await self.app.bus.drain()

    async def _until(self, done: int) -> None:
        while self.completed < done:
            await asyncio.sleep(0)
            await self.app.bus.drain()

    @property
    def completed(self) -> int:
        """How many utterances the pipelines have finished with."""
        return self.recorder.count(UtteranceCompleted)


@pytest.fixture
async def assembled() -> AsyncIterator[Assembled]:
    """A fully assembled application on instant mock providers."""
    app = Application(
        providers=build_providers(
            recognition=False, translation=False, synthesis=False, chunk_delay=0.0
        ),
        audio=False,
    )
    await app.bus.start()
    recorder = record_all(app.bus)
    await app.start()
    try:
        yield Assembled(app=app, recorder=recorder)
    finally:
        await app.stop()


async def test_both_pipelines_start(assembled: Assembled) -> None:
    assert assembled.app.controller.state_of(PipelineId.INBOUND) is PipelineState.RUNNING
    assert assembled.app.controller.state_of(PipelineId.OUTBOUND) is PipelineState.RUNNING


async def test_typed_remote_phrase_becomes_russian(assembled: Assembled) -> None:
    await assembled.say(PipelineId.INBOUND, "where do you study", done=1)

    completed = assembled.recorder.of(TranslationCompleted)
    assert len(completed) == 1
    assert strip_marker(completed[0].translated_text) == "where do you study"  # type: ignore[attr-defined]
    assert assembled.recorder.count(SpeechAudioChunkReady) == 0, "inbound never synthesizes"


async def test_typed_local_phrase_is_spoken_to_the_user(assembled: Assembled) -> None:
    await assembled.say(PipelineId.OUTBOUND, "я учусь в университете", done=1)

    assert assembled.recorder.count(SpeechAudioChunkReady) > 5, "the prompter must stream audio"
    assert assembled.recorder.count(PrompterPlaybackFinished) == 1


async def test_latency_is_measured_end_to_end(assembled: Assembled) -> None:
    """The status bar needs this figure, so the wiring must produce it."""
    await assembled.say(PipelineId.OUTBOUND, "проверка задержки", done=1)

    measured = [
        event
        for event in assembled.recorder.of(LatencyMeasured)
        if event.stage is PipelineStage.END_TO_END  # type: ignore[attr-defined]
    ]
    assert len(measured) == 1
    assert measured[0].elapsed_ms > 0  # type: ignore[attr-defined]


async def test_conversation_is_remembered_across_pipelines(assembled: Assembled) -> None:
    await assembled.say(PipelineId.INBOUND, "how are you", done=1)
    await assembled.say(PipelineId.OUTBOUND, "всё хорошо", done=2)

    transcript = assembled.app.memory.window().as_transcript()
    assert transcript == "remote: how are you\nlocal: всё хорошо"


async def test_empty_phrase_is_ignored(assembled: Assembled) -> None:
    assembled.app.bus.publish(
        SimulatedUtteranceRequested(pipeline=PipelineId.OUTBOUND, text="   ")
    )
    await assembled.app.bus.drain()
    assert assembled.completed == 0


async def test_stop_releases_everything(assembled: Assembled) -> None:
    await assembled.app.stop()
    assert not assembled.app.bus.is_running
    assert assembled.app.controller.state_of(PipelineId.OUTBOUND) is PipelineState.STOPPED


async def test_startup_events_reach_a_bridge_attached_first() -> None:
    """The interface must learn that the session started.

    Start-up publishes the session and pipeline state events, so a subscriber
    attached afterwards would show a stopped application that is in fact
    running. main.py therefore attaches before starting.
    """
    from ui.event_bridge import EventBridge

    app = Application(
        providers=build_providers(
            recognition=False, translation=False, synthesis=False, chunk_delay=0.0
        ),
        audio=False,
    )
    bridge = EventBridge(app.bus)
    running: list[bool] = []
    states: list[tuple[object, object]] = []
    bridge.session_running.connect(running.append)
    bridge.pipeline_state_changed.connect(lambda p, s: states.append((p, s)))

    bridge.attach()
    await app.start()
    await app.bus.drain()
    try:
        assert running == [True]
        assert (PipelineId.OUTBOUND, PipelineState.RUNNING) in states
    finally:
        bridge.detach()
        await app.stop()
