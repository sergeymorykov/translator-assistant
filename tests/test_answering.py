"""Suggested replies: parsing, the notes, the pipeline and the interface."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest

from config import settings
from config.prompts import ANSWER_MARKERS, NO_ANSWER
from core.event_bus import EventBus
from core.events.answer import (
    AnswerDeclined,
    AnswerRequested,
    AnswerSuggested,
    MeetingBriefChanged,
)
from core.events.base import PipelineId, new_correlation_id
from core.events.conversation import ConversationTurnUpdated
from core.events.prompter import PrompterPlaybackStarted
from core.events.ui import AnswerToggleRequested
from core.models.answer import SuggestedAnswer
from core.models.conversation import ConversationWindow
from core.models.enums import Language
from core.models.health import ServiceKind
from pipeline.controller import PipelineController
from services.answer import AnswerProvider, ClaudeAnswerProvider, MockAnswerProvider
from services.errors import ProviderError, ProviderUnavailableError
from services.meeting import MeetingBrief
from services.stt import MockSpeechToTextProvider
from services.translation import MockTranslationProvider
from services.tts import MockTextToSpeechProvider
from tests.conftest import Recorder, SignalSpy, make_frame, record_all
from tests.harness import TEST_MS_PER_CHARACTER
from ui.event_bridge import EventBridge

QUESTION = "How did you handle the latency problem?"


# -- the model's reply -----------------------------------------------------


class FakeReply:
    """What the SDK hands back for a non-streaming request."""

    def __init__(self, text: str) -> None:
        self.content = [type("Block", (), {"text": text})()]


class FakeMessages:
    def __init__(self, text: str, *, error: Exception | None = None) -> None:
        self._text = text
        self._error = error
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> FakeReply:
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return FakeReply(self._text)


class FakeClient:
    def __init__(self, text: str, *, error: Exception | None = None) -> None:
        self.messages = FakeMessages(text, error=error)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def answerer(text: str, *, error: Exception | None = None) -> tuple[
    ClaudeAnswerProvider, FakeClient
]:
    client = FakeClient(text, error=error)
    return ClaudeAnswerProvider(client=client), client


def shaped(english: str, russian: str) -> str:
    return f"{ANSWER_MARKERS[0]}\n{english}\n{ANSWER_MARKERS[1]}\n{russian}"


async def suggest(provider: AnswerProvider, *, brief: str = "") -> SuggestedAnswer:
    return await provider.suggest(QUESTION, brief=brief, context=ConversationWindow())


def test_the_protocol_is_satisfied() -> None:
    assert isinstance(MockAnswerProvider(), AnswerProvider)
    assert isinstance(answerer("")[0], AnswerProvider)


async def test_both_languages_come_back_from_one_call() -> None:
    """Generating one and translating the other would cost a second round trip."""
    provider, client = answerer(shaped("We moved it to a thread.", "Мы вынесли это в поток."))

    answer = await suggest(provider)

    assert answer.english == "We moved it to a thread."
    assert answer.russian == "Мы вынесли это в поток."
    assert len(client.messages.calls) == 1


async def test_nothing_to_answer_is_a_normal_outcome() -> None:
    """Not every remote turn is a question, and inventing a reply to one is worse."""
    provider, _ = answerer(NO_ANSWER)

    assert (await suggest(provider)).is_empty


@pytest.mark.parametrize(
    "reply",
    ["", "   ", "just some prose with no markers", f"{ANSWER_MARKERS[1]}\nтолько русский"],
)
async def test_an_unparsable_reply_suggests_nothing(reply: str) -> None:
    """A suggestion is read out loud, so a half understood one must not be shown."""
    provider, _ = answerer(reply)

    assert (await suggest(provider)).is_empty


async def test_an_assistant_persona_is_rejected() -> None:
    """The endpoint injects its own prompt and has answered in its own voice."""
    provider, _ = answerer("I'm Kiro and I cannot help with that.")

    with pytest.raises(ProviderError, match="assistant"):
        await suggest(provider)


async def test_the_notes_reach_the_model() -> None:
    provider, client = answerer(shaped("Yes.", "Да."))

    await suggest(provider, brief="Проект называется Telemost. Задержка 3 секунды.")

    sent = str(client.messages.calls[0]["messages"][0]["content"])
    assert "Telemost" in sent
    assert QUESTION in sent


async def test_a_slow_reply_is_given_up_on() -> None:
    """The user is waiting to speak; a late suggestion is worse than none."""

    class SlowMessages(FakeMessages):
        async def create(self, **kwargs: Any) -> FakeReply:
            await asyncio.sleep(1.0)
            return FakeReply("")

    client = FakeClient("")
    client.messages = SlowMessages("")
    provider = ClaudeAnswerProvider(client=client, deadline=0.05)

    with pytest.raises(ProviderError, match="longer than"):
        await suggest(provider)


async def test_a_closed_provider_refuses_work() -> None:
    provider, _ = answerer(shaped("Yes.", "Да."))
    await provider.aclose()

    with pytest.raises(ProviderUnavailableError):
        await suggest(provider)


# -- the meeting notes -----------------------------------------------------


async def test_the_notes_follow_what_the_user_types(bus: EventBus) -> None:
    brief = MeetingBrief(bus)
    brief.start()

    bus.publish(MeetingBriefChanged(brief="  тема: асинхронный конвейер  "))
    await bus.drain()

    assert brief.text == "тема: асинхронный конвейер"
    assert not brief.is_empty


async def test_the_notes_are_bounded(bus: EventBus) -> None:
    """They are sent on every question, so they cannot be unbounded."""
    brief = MeetingBrief(bus, max_chars=20)
    brief.start()

    bus.publish(MeetingBriefChanged(brief="x" * 100))
    await bus.drain()

    assert len(brief.text) == 20


# -- through the pipeline --------------------------------------------------


async def controller_with(
    bus: EventBus, provider: MockAnswerProvider, *, brief: MeetingBrief | None = None
) -> tuple[PipelineController, Recorder]:
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN, transcripts=[QUESTION]),
        outbound_stt=MockSpeechToTextProvider(Language.RU),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(ms_per_character=TEST_MS_PER_CHARACTER),
        answerer=provider,
        brief=brief if brief is not None else MeetingBrief(bus),
    )
    controller.attach()
    await controller.start()
    return controller, listener


async def ask(bus: EventBus, listener: Recorder) -> None:
    """Put one remote question through the inbound pipeline."""
    from core.events.audio import UtteranceCaptured
    from core.events.system import UtteranceCompleted

    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.INBOUND,
            frame=make_frame(),
        )
    )
    for _ in range(400):
        await asyncio.sleep(0.005)
        await bus.drain()
        if listener.count(UtteranceCompleted):
            return
    raise AssertionError("the question never finished processing")


async def test_a_question_gets_a_suggested_reply(bus: EventBus) -> None:
    controller, listener = await controller_with(bus, MockAnswerProvider())

    await ask(bus, listener)

    suggested = cast(list[AnswerSuggested], listener.of(AnswerSuggested))
    assert len(suggested) == 1
    assert suggested[0].answer.english.endswith(QUESTION)
    assert suggested[0].answer.russian
    assert suggested[0].pipeline is PipelineId.INBOUND
    await controller.stop()
    controller.detach()


async def test_the_reply_is_spoken_into_the_headphones(bus: EventBus) -> None:
    """It is what the user will say, so the prompter is exactly its job."""
    controller, listener = await controller_with(bus, MockAnswerProvider())

    await ask(bus, listener)

    spoken = cast(list[PrompterPlaybackStarted], listener.of(PrompterPlaybackStarted))
    assert len(spoken) == 1
    assert spoken[0].text.endswith(QUESTION)
    await controller.stop()
    controller.detach()


async def test_the_notes_reach_the_provider(bus: EventBus) -> None:
    brief = MeetingBrief(bus)
    brief.start()
    provider = MockAnswerProvider()
    controller, listener = await controller_with(bus, provider, brief=brief)
    bus.publish(MeetingBriefChanged(brief="проект Telemost"))
    await bus.drain()

    await ask(bus, listener)

    assert provider.last_brief == "проект Telemost"
    await controller.stop()
    controller.detach()


async def test_the_question_is_still_translated_when_no_reply_is_possible(
    bus: EventBus,
) -> None:
    """One offer failing must not cost the other; they are separate."""
    from core.events.translation import TranslationCompleted

    provider = MockAnswerProvider(available=False)
    controller, listener = await controller_with(bus, provider)

    await ask(bus, listener)

    assert listener.count(TranslationCompleted) == 1
    declined = cast(list[AnswerDeclined], listener.of(AnswerDeclined))
    assert len(declined) == 1
    assert declined[0].failed, "a service that is down is not the same as no question"
    await controller.stop()
    controller.detach()


async def test_nothing_is_suggested_for_a_remark(bus: EventBus) -> None:
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN, transcripts=["ok"]),
        outbound_stt=MockSpeechToTextProvider(Language.RU),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(ms_per_character=TEST_MS_PER_CHARACTER),
        answerer=MockAnswerProvider(),
        brief=MeetingBrief(bus),
    )
    controller.attach()
    await controller.start()

    await ask(bus, listener)

    assert not listener.of(AnswerSuggested)
    declined = cast(list[AnswerDeclined], listener.of(AnswerDeclined))
    assert len(declined) == 1
    assert not declined[0].failed, "having nothing to answer is not a fault"
    assert not listener.of(PrompterPlaybackStarted), "silence must not be spoken"
    await controller.stop()
    controller.detach()


async def test_suggestions_can_be_switched_off(bus: EventBus) -> None:
    controller, listener = await controller_with(bus, MockAnswerProvider())
    bus.publish(AnswerToggleRequested(pipeline=PipelineId.INBOUND, enabled=False))
    await bus.drain()

    await ask(bus, listener)

    assert not listener.of(AnswerRequested)
    assert not listener.of(AnswerSuggested)
    await controller.stop()
    controller.detach()


async def test_without_a_provider_nothing_is_suggested(bus: EventBus) -> None:
    """No key configured must leave the translator working and say nothing else."""
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN, transcripts=[QUESTION]),
        outbound_stt=MockSpeechToTextProvider(Language.RU),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(ms_per_character=TEST_MS_PER_CHARACTER),
    )
    controller.attach()
    await controller.start()

    await ask(bus, listener)

    assert not listener.of(AnswerRequested)
    await controller.stop()
    controller.detach()


# -- the log keeps both ----------------------------------------------------


async def test_the_reply_is_kept_with_the_turn_it_answers(bus: EventBus) -> None:
    """After a meeting the useful record is often the answer, not the question."""
    from services.conversation import ConversationMemory
    from tests.test_conversation_memory import completed

    memory = ConversationMemory(bus)
    memory.start()
    listener = record_all(bus)
    asked = new_correlation_id()

    bus.publish(completed(PipelineId.INBOUND, QUESTION, "как дела", correlation_id=asked))
    await bus.drain()
    # The suggestion lands after the turn is already recorded and drawn.
    bus.publish(
        AnswerSuggested(
            correlation_id=asked,
            pipeline=PipelineId.INBOUND,
            question=QUESTION,
            answer=SuggestedAnswer(english="Yes.", russian="Да."),
        )
    )
    await bus.drain()

    turn = memory.transcript()[0]
    assert turn.answer is not None
    assert turn.answer.english == "Yes."
    updated = cast(list[Any], listener.of(ConversationTurnUpdated))
    assert len(updated) == 1, "the row already drawn is replaced, not duplicated"


async def test_a_reply_that_arrives_first_is_not_lost(bus: EventBus) -> None:
    """Translation and suggestion run concurrently; either can finish first."""
    from services.conversation import ConversationMemory
    from tests.test_conversation_memory import completed

    memory = ConversationMemory(bus)
    memory.start()
    asked = new_correlation_id()

    bus.publish(
        AnswerSuggested(
            correlation_id=asked,
            pipeline=PipelineId.INBOUND,
            question=QUESTION,
            answer=SuggestedAnswer(english="Yes.", russian="Да."),
        )
    )
    await bus.drain()
    bus.publish(completed(PipelineId.INBOUND, QUESTION, "как дела", correlation_id=asked))
    await bus.drain()

    assert memory.transcript()[0].answer is not None


async def test_the_export_carries_the_reply(bus: EventBus, tmp_path: Any) -> None:
    from services.conversation import ConversationExporter, ConversationMemory, render_markdown
    from tests.test_conversation_memory import completed

    memory = ConversationMemory(bus)
    memory.start()
    ConversationExporter(bus, memory, directory=tmp_path).start()
    asked = new_correlation_id()
    bus.publish(completed(PipelineId.INBOUND, QUESTION, "как дела", correlation_id=asked))
    bus.publish(
        AnswerSuggested(
            correlation_id=asked,
            pipeline=PipelineId.INBOUND,
            question=QUESTION,
            answer=SuggestedAnswer(english="I use a GPU.", russian="Я использую GPU."),
        )
    )
    await bus.drain()

    document = render_markdown(memory.transcript())

    assert "I use a GPU." in document
    assert "Я использую GPU." in document


def test_the_log_switches_between_what_was_said_and_what_to_say(qt_app: object) -> None:
    from core.models.conversation import ConversationTurn
    from core.models.enums import Speaker
    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    turn = ConversationTurn(
        correlation_id=new_correlation_id(),
        speaker=Speaker.REMOTE,
        source_text=QUESTION,
        translated_text="Как вы решили проблему задержки?",
        source_language=Language.EN,
        target_language=Language.RU,
        confidence=0.9,
        created_at=0.0,
        answer=SuggestedAnswer(english="We used a GPU.", russian="Мы использовали GPU."),
    )
    panel.add_turn(turn)

    said = panel._list.item(0).text()
    panel._view.setChecked(True)
    answered = panel._list.item(0).text()

    assert QUESTION in said and "We used a GPU." not in said
    assert "We used a GPU." in answered and "Мы использовали GPU." in answered


def test_a_turn_without_a_reply_says_so(qt_app: object) -> None:
    from core.models.conversation import ConversationTurn
    from core.models.enums import Speaker
    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    panel.add_turn(
        ConversationTurn(
            correlation_id=new_correlation_id(),
            speaker=Speaker.REMOTE,
            source_text="Right.",
            translated_text="Понятно.",
            source_language=Language.EN,
            target_language=Language.RU,
            confidence=0.9,
            created_at=0.0,
        )
    )
    panel._view.setChecked(True)

    assert "ответ не предлагался" in panel._list.item(0).text()


def test_a_reply_replaces_the_row_it_belongs_to(qt_app: object) -> None:
    """It arrives after the turn is already drawn, and must not add a second."""
    from core.models.conversation import ConversationTurn
    from core.models.enums import Speaker
    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    turn = ConversationTurn(
        correlation_id=new_correlation_id(),
        speaker=Speaker.REMOTE,
        source_text=QUESTION,
        translated_text="Как?",
        source_language=Language.EN,
        target_language=Language.RU,
        confidence=0.9,
        created_at=0.0,
    )
    panel.add_turn(turn)

    from dataclasses import replace

    panel.update_turn(
        replace(turn, answer=SuggestedAnswer(english="Yes.", russian="Да."))
    )
    panel._view.setChecked(True)

    assert panel._list.count() == 1
    assert "Yes." in panel._list.item(0).text()


# -- the interface ---------------------------------------------------------


async def test_the_bridge_reports_a_suggestion(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.answer_suggested.connect(spy)

    bus.publish(
        AnswerSuggested(
            pipeline=PipelineId.INBOUND,
            question=QUESTION,
            answer=SuggestedAnswer(english="Yes.", russian="Да."),
        )
    )
    await bus.drain()

    assert spy.last == ("Yes.", "Да.")


async def test_the_bridge_tells_a_refusal_from_a_failure(
    bus: EventBus, bridge: EventBridge
) -> None:
    spy = SignalSpy()
    bridge.answer_declined.connect(spy)

    bus.publish(
        AnswerDeclined(
            pipeline=PipelineId.INBOUND, question=QUESTION, reason="offline", failed=True
        )
    )
    await bus.drain()

    assert spy.last == ("offline", True)


def test_the_panel_shows_both_languages(qt_app: object) -> None:
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_answer("We moved it to a thread.", "Мы вынесли это в поток.")

    assert panel._english.text() == "We moved it to a thread."
    assert panel._russian.text() == "Мы вынесли это в поток."


def test_the_panel_keeps_the_last_answer_when_a_request_fails(qt_app: object) -> None:
    """Losing the suggestion on screen would punish the user for a network blip."""
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_answer("Yes.", "Да.")

    panel.show_declined("offline", failed=True)

    assert panel._english.text() == "Yes."


def test_the_panel_clears_when_there_was_no_question(qt_app: object) -> None:
    from ui.panels.answer_panel import AnswerPanel

    panel = AnswerPanel()
    panel.show_answer("Yes.", "Да.")

    panel.show_declined("nothing to answer", failed=False)

    assert panel._english.text() == "—"


def test_the_notes_field_reports_what_was_typed(qt_app: object) -> None:
    from ui.panels.brief_panel import BriefPanel

    panel = BriefPanel()
    spy = SignalSpy()
    panel.brief_changed.connect(spy)

    panel.set_brief("тема встречи")

    assert panel.brief == "тема встречи"
    assert not spy.calls, "showing notes must not ask for them again"


def test_the_notes_field_warns_when_it_stops_fitting(qt_app: object) -> None:
    from ui.panels.brief_panel import BriefPanel

    panel = BriefPanel()
    panel.set_brief("x" * (settings.MEETING_BRIEF_MAX_CHARS + 1))

    assert "не отправится" in panel._counter.text()


def test_a_suggestion_failure_is_reported_as_a_translation_fault() -> None:
    """It shares the endpoint with translation, so it degrades the same service."""
    error = ProviderError(ServiceKind.TRANSLATION, "offline")
    assert error.service is ServiceKind.TRANSLATION
