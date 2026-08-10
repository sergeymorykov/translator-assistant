"""Rehearsing answers against an interviewer.

The loop is: ask, speak the question, listen for the answer, ask the next thing
about what was said. It runs as one task so that "wait for the answer" can be a
plain await rather than a state machine spread across handlers.

Two things make this different from a meeting rather than a mode of it. The
question is injected as if the other participant had said it, so translation,
the suggested reply and the log all work unchanged. And the user answers in
English - that is what is being practised - so their speech is recognized as
English here instead of being translated from Russian by the outbound pipeline,
which stands down for the duration.
"""

from __future__ import annotations

import asyncio
import logging

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.practice import (
    PracticeAnswerHeard,
    PracticeQuestionAsked,
    PracticeStartRequested,
    PracticeStateChanged,
    PracticeStopRequested,
)
from core.events.ui import MicrophoneMuteToggled, SimulatedUtteranceRequested
from services.errors import ProviderError
from services.meeting import MeetingBrief
from services.practice.interviewer import Exchange, InterviewerProvider
from services.practice.voice import AgentVoice
from services.stt.stt_provider import SpeechToTextProvider

logger = logging.getLogger(__name__)

_FINISHED = "the interviewer has nothing more to ask"


class PracticeSession:
    """Runs a rehearsal from the first question to the last."""

    def __init__(
        self,
        bus: EventBus,
        *,
        interviewer: InterviewerProvider,
        brief: MeetingBrief,
        listener: SpeechToTextProvider,
        voice: AgentVoice | None = None,
        answer_timeout: float = settings.PRACTICE_ANSWER_TIMEOUT_S,
        continuation: float = settings.PRACTICE_ANSWER_CONTINUATION_S,
    ) -> None:
        self._bus = bus
        self._interviewer = interviewer
        self._brief = brief
        self._listener = listener
        self._voice = voice
        self._answer_timeout = answer_timeout
        self._continuation = continuation
        self._task: asyncio.Task[None] | None = None
        self._heard: asyncio.Queue[UtteranceCaptured] = asyncio.Queue()
        self._asked: list[Exchange] = []
        self._subscriptions: list[Subscription] = []

    @property
    def is_running(self) -> bool:
        """Whether a rehearsal is in progress."""
        return self._task is not None and not self._task.done()

    @property
    def asked(self) -> tuple[Exchange, ...]:
        """The exchange so far."""
        return tuple(self._asked)

    def start(self) -> None:
        """Listen for the request to begin."""
        if self._subscriptions:
            return
        keep = OverflowPolicy.UNBOUNDED
        self._subscriptions = [
            self._bus.subscribe(PracticeStartRequested, self._on_start, policy=keep),
            self._bus.subscribe(PracticeStopRequested, self._on_stop, policy=keep),
            self._bus.subscribe(
                UtteranceCaptured, self._on_spoken, pipeline=PipelineId.OUTBOUND, policy=keep
            ),
        ]

    def stop(self) -> None:
        """Unsubscribe and abandon a rehearsal in progress."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()
        self._cancel()

    # -- handlers ----------------------------------------------------------

    async def _on_start(self, event: PracticeStartRequested) -> None:
        if self.is_running:
            return
        self._asked.clear()
        _drain(self._heard)
        # Answering out loud is the whole exercise, so the microphone is opened
        # for it and closed again when the rehearsal ends.
        self._bus.publish(MicrophoneMuteToggled(muted=False))
        self._bus.publish(PracticeStateChanged(running=True))
        self._task = asyncio.create_task(self._run(), name="practice")

    async def _on_stop(self, event: PracticeStopRequested) -> None:
        self._cancel()
        self._finish("stopped")

    async def _on_spoken(self, event: UtteranceCaptured) -> None:
        """The user said something; only a rehearsal in progress wants it."""
        if self.is_running:
            self._heard.put_nowait(event)

    # -- the loop ----------------------------------------------------------

    async def _run(self) -> None:
        """Ask, speak, listen, repeat."""
        try:
            while True:
                question = await self._next_question()
                if not question:
                    self._finish(_FINISHED)
                    return
                self._asked.append(Exchange(question=question))
                await self._ask(question)
                answer = await self._listen()
                self._asked[-1] = Exchange(question=question, answer=answer)
        except asyncio.CancelledError:
            raise
        except ProviderError as error:
            self._finish(error.message)
        except Exception:
            logger.exception("The rehearsal stopped unexpectedly")
            self._finish("the rehearsal stopped unexpectedly")

    async def _next_question(self) -> str:
        return await self._interviewer.ask(brief=self._brief.text, asked=tuple(self._asked))

    async def _ask(self, question: str) -> None:
        """Put the question where a question from the meeting would appear."""
        self._bus.publish(
            PracticeQuestionAsked(
                correlation_id=new_correlation_id(),
                pipeline=PipelineId.INBOUND,
                question=question,
                index=len(self._asked),
            )
        )
        self._bus.publish(
            SimulatedUtteranceRequested(pipeline=PipelineId.INBOUND, text=question)
        )
        if self._voice is not None:
            await self._voice.say(question)

    async def _listen(self) -> str:
        """Wait for the user to answer, and recognize it as English."""
        _drain(self._heard)
        try:
            first = await asyncio.wait_for(self._heard.get(), timeout=self._answer_timeout)
        except TimeoutError:
            logger.info("No answer within %.0f s; moving on", self._answer_timeout)
            return ""
        parts = await self._collect(first)
        answer, confidence = await self._recognize(parts)
        self._bus.publish(
            PracticeAnswerHeard(
                correlation_id=first.correlation_id,
                pipeline=PipelineId.OUTBOUND,
                answer=answer,
                confidence=confidence,
            )
        )
        return answer

    async def _collect(self, first: UtteranceCaptured) -> list[UtteranceCaptured]:
        """Keep listening: a pause inside an answer does not end the answer.

        The segmenter closes an utterance after a silence tuned for a meeting
        phrase, so one spoken answer reaches us as several. Stopping at the first
        of them took half an answer and left the rest to arrive after the next
        question had been asked, where it was recorded as the answer to that one.
        Waiting a little longer after each fragment is what tells "still
        answering" apart from "finished".
        """
        parts = [first]
        while True:
            try:
                parts.append(
                    await asyncio.wait_for(self._heard.get(), timeout=self._continuation)
                )
            except TimeoutError:
                if len(parts) > 1:
                    logger.info("The answer arrived in %d fragments", len(parts))
                return parts

    async def _recognize(self, parts: list[UtteranceCaptured]) -> tuple[str, float]:
        """The user's own words, in the language they are practising.

        Each fragment is recognized on its own and the texts are joined: the
        pipeline layer does not reach into the audio layer to splice frames, and
        a fragment is already a whole clause rather than a cut-off word.
        """
        texts: list[str] = []
        scores: list[float] = []
        for part in parts:
            text, confidence = await self._transcribe(part)
            if text.strip():
                texts.append(text.strip())
                scores.append(confidence)
        if not texts:
            return "", 0.0
        return " ".join(texts), sum(scores) / len(scores)

    async def _transcribe(self, captured: UtteranceCaptured) -> tuple[str, float]:
        """The final transcript of one fragment."""
        text, confidence = "", 0.0
        async for chunk in self._listener.transcribe(captured.frame):
            if chunk.is_final:
                text, confidence = chunk.text, chunk.confidence
        return text, confidence

    # -- ending ------------------------------------------------------------

    def _cancel(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()

    def _finish(self, reason: str) -> None:
        """Close the rehearsal down and put the microphone back to sleep."""
        self._bus.publish(MicrophoneMuteToggled(muted=True))
        self._bus.publish(PracticeStateChanged(running=False, reason=reason))
        logger.info("Rehearsal finished: %s", reason)


def _drain(queue: asyncio.Queue[UtteranceCaptured]) -> None:
    """Forget anything said before the question was asked."""
    while not queue.empty():
        queue.get_nowait()
