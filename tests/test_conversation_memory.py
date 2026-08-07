"""Conversation memory: the context both pipelines feed and the translator reads."""

from __future__ import annotations

from core.event_bus import EventBus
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
from tests.conftest import record_all


def completed(pipeline: PipelineId, source: str, translated: str) -> TranslationCompleted:
    """Build a completed translation for one pipeline."""
    return TranslationCompleted(
        correlation_id=new_correlation_id(),
        pipeline=pipeline,
        source_text=source,
        translated_text=translated,
        source_language=pipeline.source_language,
        target_language=pipeline.target_language,
        confidence=0.9,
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
