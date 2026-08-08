"""Pipeline controller: lifecycle and both pipelines end to end."""

from __future__ import annotations

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.prompter import (
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechAudioChunkReady,
    SpeechSynthesisCompleted,
)
from core.events.stt import TranscriptFinalized, TranscriptPartial
from core.events.system import (
    PipelineStateChanged,
    SessionStarted,
    SessionStopped,
    UtteranceCompleted,
)
from core.events.translation import TranslationCompleted
from core.models.enums import Language, PipelineState
from tests.conftest import make_frame
from tests.harness import Harness, build_harness, settle, speak_into

# -- lifecycle -------------------------------------------------------------


async def test_start_brings_both_pipelines_up(harness: Harness) -> None:
    assert harness.controller.state_of(PipelineId.INBOUND) is PipelineState.RUNNING
    assert harness.controller.state_of(PipelineId.OUTBOUND) is PipelineState.RUNNING
    assert harness.listener.count(SessionStarted) == 1


async def test_state_transitions_are_published(harness: Harness) -> None:
    states = [
        (e.pipeline, e.state)  # type: ignore[attr-defined]
        for e in harness.listener.of(PipelineStateChanged)
    ]
    assert (PipelineId.INBOUND, PipelineState.STARTING) in states
    assert (PipelineId.OUTBOUND, PipelineState.RUNNING) in states


async def test_stop_shuts_both_pipelines_down(harness: Harness) -> None:
    await harness.controller.stop()
    await harness.bus.drain()
    assert harness.controller.state_of(PipelineId.INBOUND) is PipelineState.STOPPED
    assert harness.controller.state_of(PipelineId.OUTBOUND) is PipelineState.STOPPED
    assert harness.listener.count(SessionStopped) == 1


# -- inbound pipeline ------------------------------------------------------


async def test_inbound_produces_russian_text_and_no_speech(harness: Harness) -> None:
    """Understanding the other person never involves the prompter."""
    await speak_into(harness, PipelineId.INBOUND, "how are you doing")

    completed = harness.listener.of(TranslationCompleted)
    assert len(completed) == 1
    assert completed[0].target_language is Language.RU  # type: ignore[attr-defined]
    assert harness.listener.count(SpeechAudioChunkReady) == 0
    assert harness.listener.count(PrompterPlaybackStarted) == 0


async def test_inbound_streams_partial_transcripts(harness: Harness) -> None:
    await speak_into(harness, PipelineId.INBOUND, "one two three")
    assert harness.listener.count(TranscriptPartial) == 2
    assert harness.listener.count(TranscriptFinalized) == 1


# -- outbound pipeline -----------------------------------------------------


async def test_outbound_speaks_into_the_headphones(bus: EventBus) -> None:
    # A phrase of realistic length, because counting the blocks is the point:
    # the shortened one the rest of the suite uses fits into a handful of them.
    own = await build_harness(bus, ms_per_character=60.0)
    try:
        await speak_into(own, PipelineId.OUTBOUND, "привет как дела")

        completed = own.listener.of(TranslationCompleted)
        assert completed[0].target_language is Language.EN  # type: ignore[attr-defined]
        assert own.listener.count(PrompterPlaybackStarted) == 1
        assert own.listener.count(PrompterPlaybackFinished) == 1
        assert own.listener.count(SpeechAudioChunkReady) > 5, "synthesis must stream"
    finally:
        await own.shutdown()


async def test_playback_starts_before_synthesis_completes(harness: Harness) -> None:
    """The first chunk must reach the ears long before the last one is made."""
    await speak_into(harness, PipelineId.OUTBOUND, "довольно длинная русская фраза")

    order = [
        type(event).__name__
        for event in harness.listener.events
        if isinstance(
            event, PrompterPlaybackStarted | SpeechAudioChunkReady | SpeechSynthesisCompleted
        )
    ]
    assert order[0] == "PrompterPlaybackStarted"
    assert order[-1] == "SpeechSynthesisCompleted"
    assert order.count("SpeechAudioChunkReady") > 5


async def test_utterance_completed_closes_every_utterance(harness: Harness) -> None:
    await speak_into(harness, PipelineId.INBOUND, "hello")
    await speak_into(harness, PipelineId.OUTBOUND, "привет")
    assert harness.listener.count(UtteranceCompleted) == 2


# -- conversation context --------------------------------------------------


async def test_context_from_both_pipelines_reaches_the_translator(harness: Harness) -> None:
    """The translator must see what was said before, by either participant."""
    await speak_into(harness, PipelineId.INBOUND, "where do you study")
    await speak_into(harness, PipelineId.OUTBOUND, "я учусь в университете")

    transcript = harness.translator.last_context.as_transcript()
    assert "remote: where do you study" in transcript


# -- ordering --------------------------------------------------------------


async def test_utterances_keep_their_order(harness: Harness) -> None:
    """The conversation log must not reorder what was said."""
    for text in ("первая", "вторая", "третья"):
        harness.outbound_stt.push(text)
        harness.bus.publish(
            UtteranceCaptured(
                correlation_id=new_correlation_id(),
                pipeline=PipelineId.OUTBOUND,
                frame=make_frame(),
            )
        )
    await settle(harness, completed=3)

    said = [turn.source_text for turn in harness.memory.window().turns]
    assert said == ["первая", "вторая", "третья"]
