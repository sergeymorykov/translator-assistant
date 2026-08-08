"""Conversation memory: the context both pipelines feed and the translator reads."""

from __future__ import annotations

from uuid import UUID

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.conversation import (
    ConversationCleared,
    ConversationContextChanged,
    ConversationUpdated,
)
from core.events.translation import TranslationCompleted, TranslationSkipped
from core.events.ui import ConversationClearRequested
from core.models.enums import Speaker
from services.conversation import ConversationMemory
from tests.conftest import make_frame, record_all


def completed(
    pipeline: PipelineId,
    source: str,
    translated: str,
    *,
    correlation_id: UUID | None = None,
) -> TranslationCompleted:
    """Build a completed translation for one pipeline."""
    return TranslationCompleted(
        correlation_id=correlation_id or new_correlation_id(),
        pipeline=pipeline,
        source_text=source,
        translated_text=translated,
        source_language=pipeline.source_language,
        target_language=pipeline.target_language,
        confidence=0.9,
    )


def captured(pipeline: PipelineId, correlation_id: UUID, *, at: float) -> UtteranceCaptured:
    """The moment an utterance was spoken, which is what orders the record."""
    return UtteranceCaptured(
        correlation_id=correlation_id,
        pipeline=pipeline,
        created_at=at,
        frame=make_frame(),
    )


async def test_records_turns_from_both_participants(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=10)
    memory.start()
    bus.publish(completed(PipelineId.INBOUND, "how are you", "как дела"))
    bus.publish(completed(PipelineId.OUTBOUND, "я в порядке", "I am fine"))
    await bus.drain()

    turns = memory.window().turns
    assert [turn.speaker for turn in turns] == [Speaker.REMOTE, Speaker.LOCAL]
    assert [turn.source_text for turn in turns] == ["how are you", "я в порядке"]


async def test_turns_are_ordered_by_when_they_were_said(bus: EventBus) -> None:
    """The pipelines run at different speeds, so arrival order is not order.

    An outbound turn is only finished once its prompt has been spoken, so its
    translation lands well after a remote turn that was said later. Left in
    arrival order the conversation reads as one speaker then the other, and the
    model is handed a reply before the question it answers.
    """
    memory = ConversationMemory(bus, size=10)
    memory.start()
    asked, answered = new_correlation_id(), new_correlation_id()
    bus.publish(captured(PipelineId.OUTBOUND, answered, at=1.0))
    bus.publish(captured(PipelineId.INBOUND, asked, at=2.0))
    # The remote translation comes back first, though it was said second.
    bus.publish(completed(PipelineId.INBOUND, "and you?", "а ты?", correlation_id=asked))
    bus.publish(completed(PipelineId.OUTBOUND, "я готов", "I am ready", correlation_id=answered))
    await bus.drain()

    assert [turn.source_text for turn in memory.transcript()] == ["я готов", "and you?"]
    assert [turn.source_text for turn in memory.window().turns] == ["я готов", "and you?"]


async def test_a_turn_without_a_captured_utterance_still_lands(bus: EventBus) -> None:
    """Nothing may be dropped just because its capture event was not seen."""
    memory = ConversationMemory(bus, size=10)
    memory.start()
    bus.publish(completed(PipelineId.INBOUND, "orphan", "сирота"))
    await bus.drain()

    assert [turn.source_text for turn in memory.transcript()] == ["orphan"]


async def test_the_record_outlives_the_window(bus: EventBus) -> None:
    """The window is short for the translator; the record is the whole meeting.

    Keeping only the window would leave the log and the export with the last
    few turns of a conversation that ran for an hour.
    """
    memory = ConversationMemory(bus, size=3)
    memory.start()
    for index in range(8):
        bus.publish(completed(PipelineId.INBOUND, f"line {index}", "перевод"))
    await bus.drain()

    assert len(memory.window()) == 3
    assert [turn.source_text for turn in memory.transcript()] == [
        f"line {index}" for index in range(8)
    ]


async def test_clearing_empties_the_record_as_well(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=3)
    memory.start()
    bus.publish(completed(PipelineId.INBOUND, "said", "сказано"))
    await bus.drain()

    bus.publish(ConversationClearRequested())
    await bus.drain()

    assert memory.transcript() == ()


async def test_the_record_cannot_be_shorter_than_the_window(bus: EventBus) -> None:
    """It is a view onto the record, so the two cannot be configured to disagree."""
    import pytest

    with pytest.raises(ValueError, match="shorter"):
        ConversationMemory(bus, size=10, log_limit=5)


async def test_the_record_is_capped_against_an_endless_session(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=2, log_limit=4)
    memory.start()
    for index in range(7):
        bus.publish(completed(PipelineId.INBOUND, f"line {index}", "перевод"))
    await bus.drain()

    assert [turn.source_text for turn in memory.transcript()] == [
        f"line {index}" for index in range(3, 7)
    ]


async def test_window_is_limited(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=3)
    memory.start()
    for index in range(6):
        bus.publish(completed(PipelineId.INBOUND, f"line {index}", "перевод"))
    await bus.drain()

    turns = memory.window().turns
    assert len(turns) == 3
    assert [turn.source_text for turn in turns] == ["line 3", "line 4", "line 5"]


async def test_publishes_both_conversation_events(bus: EventBus) -> None:
    listener = record_all(bus)
    memory = ConversationMemory(bus, size=5)
    memory.start()
    bus.publish(completed(PipelineId.OUTBOUND, "привет", "hello"))
    await bus.drain()

    assert listener.count(ConversationUpdated) == 1
    assert listener.count(ConversationContextChanged) == 1
    changed = listener.of(ConversationContextChanged)[0]
    assert len(changed.window) == 1  # type: ignore[attr-defined]


async def test_skipped_translation_still_becomes_context(bus: EventBus) -> None:
    """Degraded mode must not create a hole in the conversation history."""
    memory = ConversationMemory(bus, size=5)
    memory.start()
    bus.publish(
        TranslationSkipped(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.INBOUND,
            source_text="original english",
            source_language=PipelineId.INBOUND.source_language,
            reason="backend offline",
            confidence=0.7,
        )
    )
    await bus.drain()

    turn = memory.window().turns[0]
    assert turn.source_text == "original english"
    assert turn.translated_text == "original english"
    assert not turn.is_translated
    # And into the record, so an export of a degraded meeting is still complete.
    assert memory.transcript() == (turn,)


async def test_clearing_empties_the_window(bus: EventBus) -> None:
    listener = record_all(bus)
    memory = ConversationMemory(bus, size=5)
    memory.start()
    bus.publish(completed(PipelineId.INBOUND, "hi", "привет"))
    await bus.drain()
    bus.publish(ConversationClearRequested())
    await bus.drain()

    assert memory.window().is_empty
    assert listener.count(ConversationCleared) == 1


async def test_transcript_rendering_names_the_speakers(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=5)
    memory.start()
    bus.publish(completed(PipelineId.INBOUND, "hello", "привет"))
    bus.publish(completed(PipelineId.OUTBOUND, "здравствуйте", "hello"))
    await bus.drain()

    transcript = memory.window().as_transcript()
    assert transcript == "remote: hello\nlocal: здравствуйте"


async def test_stop_unsubscribes(bus: EventBus) -> None:
    memory = ConversationMemory(bus, size=5)
    memory.start()
    memory.stop()
    bus.publish(completed(PipelineId.INBOUND, "ignored", "проигнорировано"))
    await bus.drain()
    assert memory.window().is_empty
