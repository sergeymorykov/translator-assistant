"""Rehearsal: the loop, the language it listens in, and what stands down."""

from __future__ import annotations

import asyncio
from typing import cast

import pytest

from core.event_bus import EventBus
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.practice import (
    AgentSpeaking,
    PracticeAnswerHeard,
    PracticeQuestionAsked,
    PracticeStartRequested,
    PracticeStateChanged,
    PracticeStopRequested,
)
from core.events.translation import TranslationCompleted
from core.events.ui import MicrophoneMuteToggled, SimulatedUtteranceRequested
from core.models.enums import Language
from pipeline.controller import PipelineController
from pipeline.practice import PracticeSession
from services.meeting import MeetingBrief
from services.practice import Exchange, InterviewerProvider, MockInterviewer
from services.stt import MockSpeechToTextProvider
from services.translation import MockTranslationProvider
from services.tts import MockTextToSpeechProvider
from tests.conftest import Recorder, make_frame, record_all
from tests.harness import TEST_MS_PER_CHARACTER

ANSWER = "My research is about fast reconstruction."


def session(
    bus: EventBus,
    *,
    interviewer: MockInterviewer | None = None,
    brief: MeetingBrief | None = None,
    answers: list[str] | None = None,
    timeout: float = 5.0,
    continuation: float = 0.02,
    reply_grace: float = 0.02,
    suggestion_wait: float = 1.0,
    playback_grace: float = 0.01,
) -> PracticeSession:
    """A rehearsal wired to scripted parts, with no voice and no audio."""
    return PracticeSession(
        bus,
        interviewer=interviewer or MockInterviewer(),
        brief=brief or MeetingBrief(bus),
        listener=MockSpeechToTextProvider(Language.EN, transcripts=answers or [ANSWER]),
        voice=None,
        answer_timeout=timeout,
        continuation=continuation,
        reply_grace=reply_grace,
        suggestion_wait=suggestion_wait,
        playback_grace=playback_grace,
    )


def speak(bus: EventBus) -> None:
    """The user answering out loud."""
    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )


async def until(recorder: Recorder, bus: EventBus, event: type, count: int) -> None:
    async def wait() -> None:
        while recorder.count(event) < count:
            await asyncio.sleep(0.005)
            await bus.drain()

    await asyncio.wait_for(wait(), timeout=10)


def test_the_protocol_is_satisfied() -> None:
    assert isinstance(MockInterviewer(), InterviewerProvider)


# -- the loop --------------------------------------------------------------


async def test_the_first_question_is_asked_and_shown_as_the_meeting(bus: EventBus) -> None:
    """It travels the inbound path, so translation and the reply come for free."""
    listener = record_all(bus)
    practice = session(bus)
    practice.start()

    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    asked = cast(list[PracticeQuestionAsked], listener.of(PracticeQuestionAsked))
    injected = cast(
        list[SimulatedUtteranceRequested], listener.of(SimulatedUtteranceRequested)
    )
    assert asked[0].question == "What is your research about?"
    assert injected[0].text == asked[0].question
    assert injected[0].pipeline is PipelineId.INBOUND
    practice.stop()


async def test_the_answer_is_heard_in_english(bus: EventBus) -> None:
    """The point of the exercise is answering in English, so it is recognized as English."""
    listener = record_all(bus)
    practice = session(bus)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await until(listener, bus, PracticeAnswerHeard, 1)

    heard = cast(list[PracticeAnswerHeard], listener.of(PracticeAnswerHeard))
    assert heard[0].answer == ANSWER
    practice.stop()


async def test_an_answer_said_in_two_breaths_is_one_answer(bus: EventBus) -> None:
    """A pause inside an answer is not the end of it.

    The segmenter cuts an utterance after a silence tuned for a meeting phrase,
    so thinking mid-sentence arrived as two. Taken as two, the first half became
    the answer and the second was recorded as the answer to the next question.
    """
    listener = record_all(bus)
    practice = session(
        bus, answers=["My research is about", "speeding up CT reconstruction."], continuation=0.2
    )
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await asyncio.sleep(0.05)
    speak(bus)
    await until(listener, bus, PracticeAnswerHeard, 1)

    heard = cast(list[PracticeAnswerHeard], listener.of(PracticeAnswerHeard))
    assert heard[0].answer == "My research is about speeding up CT reconstruction."
    practice.stop()


async def test_the_tail_of_an_answer_is_not_taken_as_the_next_one(bus: EventBus) -> None:
    """What the fault looked like: one answer spread over two questions."""
    listener = record_all(bus)
    practice = session(
        bus, answers=["I use CUDA", "for the backprojection step."], continuation=0.2
    )
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await asyncio.sleep(0.05)
    speak(bus)
    await until(listener, bus, PracticeQuestionAsked, 2)

    heard = cast(list[PracticeAnswerHeard], listener.of(PracticeAnswerHeard))
    assert len(heard) == 1, "the second fragment belongs to the first answer"
    practice.stop()


async def test_the_answer_is_not_asked_for_until_the_reply_has_been_offered(
    bus: EventBus,
) -> None:
    """The reply is written while the question is still being spoken.

    Listening straight after asking opened the answer window before the user had
    seen what to say, and the first thing that arrived was usually the
    assistant's own voice reading it to them.
    """
    from core.events.answer import AnswerRequested, AnswerSuggested
    from core.models.answer import SuggestedAnswer

    listener = record_all(bus)
    practice = session(bus, reply_grace=1.0, suggestion_wait=2.0)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    bus.publish(AnswerRequested(pipeline=PipelineId.INBOUND, question="q"))
    await bus.drain()
    speak(bus)
    await asyncio.sleep(0.05)
    await bus.drain()
    heard_before = listener.count(PracticeAnswerHeard)

    bus.publish(
        AnswerSuggested(
            pipeline=PipelineId.INBOUND,
            question="q",
            answer=SuggestedAnswer(english="Say this", russian="Скажите это"),
        )
    )
    await until(listener, bus, PracticeAnswerHeard, 1)

    assert heard_before == 0, "the turn must not end before the reply is offered"
    practice.stop()


async def test_the_prompter_reading_the_reply_is_not_an_answer(bus: EventBus) -> None:
    """It plays into the headphones the microphone sits next to."""
    from core.events.prompter import PrompterPlaybackStarted

    listener = record_all(bus)
    practice = session(bus)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="Say this"))
    await bus.drain()
    speak(bus)
    await asyncio.sleep(0.05)
    await bus.drain()

    assert listener.count(PracticeAnswerHeard) == 0
    practice.stop()


async def test_a_noise_does_not_end_the_turn(bus: EventBus) -> None:
    """A cough is not an answer, and must not bring the next question."""
    listener = record_all(bus)
    practice = session(bus, answers=["", ANSWER])
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await asyncio.sleep(0.05)
    await bus.drain()
    assert listener.count(PracticeAnswerHeard) == 0, "nothing recognizable, nothing heard"

    speak(bus)
    await until(listener, bus, PracticeAnswerHeard, 1)

    heard = cast(list[PracticeAnswerHeard], listener.of(PracticeAnswerHeard))
    assert heard[0].answer == ANSWER
    practice.stop()


async def test_a_rehearsal_without_suggestions_is_not_delayed(bus: EventBus) -> None:
    """Nobody is preparing a reply, so there is nothing to wait for."""
    listener = record_all(bus)
    practice = session(bus, reply_grace=0.05, suggestion_wait=30.0)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await until(listener, bus, PracticeAnswerHeard, 1)

    practice.stop()


async def test_the_next_question_follows_the_answer(bus: EventBus) -> None:
    listener = record_all(bus)
    interviewer = MockInterviewer()
    practice = session(bus, interviewer=interviewer)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await until(listener, bus, PracticeQuestionAsked, 2)

    assert interviewer.last_asked[0] == Exchange(
        question="What is your research about?", answer=ANSWER
    )
    practice.stop()


async def test_the_notes_reach_the_interviewer(bus: EventBus) -> None:
    from core.events.answer import MeetingBriefChanged

    listener = record_all(bus)
    brief = MeetingBrief(bus)
    brief.start()
    interviewer = MockInterviewer()
    practice = session(bus, interviewer=interviewer, brief=brief)
    practice.start()
    bus.publish(MeetingBriefChanged(brief="реконструкция КТ"))
    await bus.drain()

    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    assert interviewer.last_brief == "реконструкция КТ"
    practice.stop()


async def test_the_rehearsal_ends_when_there_is_nothing_left_to_ask(bus: EventBus) -> None:
    listener = record_all(bus)
    practice = session(bus, interviewer=MockInterviewer(("Only one question?",)))
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    speak(bus)
    await until(listener, bus, PracticeStateChanged, 2)

    states = cast(list[PracticeStateChanged], listener.of(PracticeStateChanged))
    assert [state.running for state in states] == [True, False]
    practice.stop()


async def test_a_silent_user_is_moved_on_from(bus: EventBus) -> None:
    """Thinking is not refusing, but the rehearsal cannot wait for ever."""
    listener = record_all(bus)
    practice = session(bus, timeout=0.05)
    practice.start()

    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 2)

    assert not listener.of(PracticeAnswerHeard)
    practice.stop()


async def test_stopping_ends_it(bus: EventBus) -> None:
    listener = record_all(bus)
    practice = session(bus)
    practice.start()
    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)

    bus.publish(PracticeStopRequested())
    await bus.drain()
    await asyncio.sleep(0.05)
    await bus.drain()

    assert not practice.is_running
    practice.stop()


# -- the microphone --------------------------------------------------------


async def test_the_microphone_opens_for_the_rehearsal_and_closes_after(
    bus: EventBus,
) -> None:
    """Answering out loud is the exercise; the rest of the time it stays shut."""
    listener = record_all(bus)
    practice = session(bus, interviewer=MockInterviewer(("Only one?",)))
    practice.start()

    bus.publish(PracticeStartRequested())
    await until(listener, bus, PracticeQuestionAsked, 1)
    speak(bus)
    await until(listener, bus, PracticeStateChanged, 2)

    toggles = cast(list[MicrophoneMuteToggled], listener.of(MicrophoneMuteToggled))
    assert [toggle.muted for toggle in toggles] == [False, True]
    practice.stop()


async def test_the_meeting_pipeline_stands_down_while_rehearsing(bus: EventBus) -> None:
    """The user answers in English; translating it from Russian is nonsense."""
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(Language.RU, transcripts=["my research"]),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(ms_per_character=TEST_MS_PER_CHARACTER),
    )
    controller.attach()
    await controller.start()

    bus.publish(PracticeStateChanged(running=True))
    await bus.drain()
    speak(bus)
    await bus.drain()
    await asyncio.sleep(0.05)
    await bus.drain()

    outbound = [
        event
        for event in listener.of(TranslationCompleted)
        if event.pipeline is PipelineId.OUTBOUND
    ]
    assert not outbound, "the rehearsal owns what the user says"
    await controller.stop()
    controller.detach()


async def test_the_meeting_pipeline_comes_back_afterwards(bus: EventBus) -> None:
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(Language.RU, transcripts=["моя работа"]),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(ms_per_character=TEST_MS_PER_CHARACTER),
    )
    controller.attach()
    await controller.start()
    bus.publish(PracticeStateChanged(running=True))
    await bus.drain()

    bus.publish(PracticeStateChanged(running=False, reason="stopped"))
    await bus.drain()
    speak(bus)
    await until(listener, bus, TranslationCompleted, 1)

    assert listener.count(TranslationCompleted) == 1
    await controller.stop()
    controller.detach()


# -- the interviewer's voice ----------------------------------------------


async def test_the_microphone_is_gated_while_the_agent_speaks(bus: EventBus) -> None:
    """Otherwise it records the question as the answer to it."""
    from audio.playback_gate import PlaybackGate

    gate = PlaybackGate(bus, tail_ms=0.0)
    gate.start()

    bus.publish(AgentSpeaking(pipeline=PipelineId.INBOUND, speaking=True))
    await bus.drain()
    speaking = gate.is_echoing
    bus.publish(AgentSpeaking(pipeline=PipelineId.INBOUND, speaking=False))
    await bus.drain()

    assert speaking
    assert gate.is_open
    gate.stop()


# -- the interface ---------------------------------------------------------


def test_the_panel_switches_between_start_and_stop(qt_app: object) -> None:
    from tests.conftest import SignalSpy
    from ui.panels.practice_panel import PracticePanel

    panel = PracticePanel()
    started, stopped = SignalSpy(), SignalSpy()
    panel.start_requested.connect(started)
    panel.stop_requested.connect(stopped)

    panel._toggle.click()
    panel.show_running(True, "")
    panel._toggle.click()

    assert len(started.calls) == 1
    assert len(stopped.calls) == 1


def test_the_panel_shows_what_it_heard(qt_app: object) -> None:
    from ui.panels.practice_panel import PracticePanel

    panel = PracticePanel()
    panel.show_answer(ANSWER, 0.81)

    assert ANSWER in panel._heard.text()
    assert "81%" in panel._state.text()


def test_the_panel_says_when_nothing_was_understood(qt_app: object) -> None:
    from ui.panels.practice_panel import PracticePanel

    panel = PracticePanel()
    panel.show_answer("", 0.0)

    assert "ничего не разобрал" in panel._heard.text()


async def test_the_bridge_reports_the_rehearsal(bus: EventBus) -> None:
    from tests.conftest import SignalSpy
    from ui.event_bridge import EventBridge

    bridge = EventBridge(bus)
    bridge.attach()
    spy = SignalSpy()
    bridge.practice_answer.connect(spy)
    try:
        bus.publish(
            PracticeAnswerHeard(pipeline=PipelineId.OUTBOUND, answer=ANSWER, confidence=0.7)
        )
        await bus.drain()
    finally:
        bridge.detach()

    assert spy.last == (ANSWER, pytest.approx(0.7))
