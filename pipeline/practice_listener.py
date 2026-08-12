"""Everything between asking a rehearsal question and having an answer to it.

Split out of the session, which is about the conversation: what to ask next, in
what voice, and when the rehearsal is over. This is about one turn of listening,
and there is more to that than waiting for a microphone.

Three things had to be got right, and each of them was a fault first.

The answer window must not open before the user has been given the reply. The
question travels the inbound pipeline, so the suggested reply is written and
read out loud while the question is still being spoken; listening straight after
asking meant the turn could end before the user had read anything.

The assistant's own voice is not an answer. The prompter plays into the same
headphones the microphone sits next to, and what came back was taken as a reply
to a question the user had not seen.

A pause inside an answer does not end it, and a noise does not begin one.
"""

from __future__ import annotations

import asyncio
import logging
import time

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.answer import AnswerDeclined, AnswerRequested, AnswerSuggested
from core.events.audio import UtteranceCaptured
from core.events.base import Event, PipelineId
from core.events.practice import PracticeAnswerHeard
from core.events.prompter import (
    PlaybackCancelled,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
)
from services.stt.stt_provider import SpeechToTextProvider

logger = logging.getLogger(__name__)


class AnswerListener:
    """Waits for the reply to be offered, then for the user to say theirs."""

    def __init__(
        self,
        bus: EventBus,
        *,
        listener: SpeechToTextProvider,
        answer_timeout: float = settings.PRACTICE_ANSWER_TIMEOUT_S,
        continuation: float = settings.PRACTICE_ANSWER_CONTINUATION_S,
        suggestion_wait: float = settings.PRACTICE_SUGGESTION_WAIT_S,
        reply_grace: float = settings.PRACTICE_REPLY_GRACE_S,
        playback_grace: float = settings.PRACTICE_PLAYBACK_GRACE_S,
    ) -> None:
        self._bus = bus
        self._listener = listener
        self._answer_timeout = answer_timeout
        self._continuation = continuation
        self._suggestion_wait = suggestion_wait
        self._reply_grace = reply_grace
        self._playback_grace = playback_grace
        self._heard: asyncio.Queue[UtteranceCaptured] = asyncio.Queue()
        self._listening = False
        self._requested = asyncio.Event()
        """Set once a reply to the current question is being worked out at all."""
        self._offered = asyncio.Event()
        """Set once a reply to the current question has been offered, or refused."""
        self._quiet = asyncio.Event()
        """Clear while the assistant's own voice is in the headphones."""
        self._quiet.set()

    # -- wiring ------------------------------------------------------------

    def subscribe(self) -> list[Subscription]:
        """Subscriptions for the session to hold and release."""
        keep = OverflowPolicy.UNBOUNDED
        out = PipelineId.OUTBOUND
        subscribe = self._bus.subscribe
        return [
            subscribe(UtteranceCaptured, self._on_spoken, pipeline=out, policy=keep),
            # What the assistant is doing between the question and the answer:
            # working out a reply, offering it, and reading it out loud.
            subscribe(AnswerRequested, self._on_requested, policy=keep),
            subscribe(AnswerSuggested, self._on_offered, policy=keep),
            subscribe(AnswerDeclined, self._on_offered, policy=keep),
            subscribe(PrompterPlaybackStarted, self._on_speaking, pipeline=out, policy=keep),
            subscribe(PrompterPlaybackFinished, self._on_silent, pipeline=out, policy=keep),
            subscribe(PlaybackCancelled, self._on_silent, pipeline=out, policy=keep),
        ]

    def set_listening(self, listening: bool) -> None:
        """Whether a rehearsal is in progress and wants what it hears."""
        self._listening = listening
        if not listening:
            self._drain()

    # -- one turn ----------------------------------------------------------

    def begin_turn(self) -> None:
        """The question is out; everything said before it is forgotten.

        Anything said from here on is an answer to it, whether the user waits
        for the suggested reply or already knows what to say.
        """
        self._requested.clear()
        self._offered.clear()
        self._drain()

    async def wait_for_the_reply(self) -> None:
        """Do not ask for an answer before the user has been given one."""
        if not await _happened(self._requested, self._reply_grace):
            logger.debug("No reply is being worked out; listening straight away")
            return
        if not await _happened(self._offered, self._suggestion_wait):
            logger.info("No reply offered within %.0f s; listening anyway", self._suggestion_wait)
            return
        # The reply is published a moment before its first block of audio
        # reaches the headphones, and silence that has not started yet reads as
        # silence.
        await asyncio.sleep(self._playback_grace)
        await self._quiet.wait()

    async def listen(self) -> str:
        """Wait for the user to answer, and recognize it as English.

        A noise is not an answer. What comes back as nothing recognizable does
        not end the turn: the rehearsal keeps listening until it hears words, or
        until the answer time runs out.
        """
        deadline = time.monotonic() + self._answer_timeout
        while True:
            first = await self._next_utterance(deadline)
            if first is None:
                logger.info("No answer within %.0f s; moving on", self._answer_timeout)
                return ""
            parts = await self._collect(first)
            answer, confidence = await self._recognize(parts)
            if not answer:
                logger.info("Nothing recognizable in what was said; still listening")
                continue
            self._bus.publish(
                PracticeAnswerHeard(
                    correlation_id=first.correlation_id,
                    pipeline=PipelineId.OUTBOUND,
                    answer=answer,
                    confidence=confidence,
                )
            )
            return answer

    # -- handlers ----------------------------------------------------------

    async def _on_spoken(self, event: UtteranceCaptured) -> None:
        """The user said something; only a rehearsal in progress wants it.

        Not while the assistant itself is talking. The prompter plays into the
        same headphones the microphone sits next to, so its own voice comes back
        as an answer - one given before the user has read the reply, which then
        ends their turn and brings the next question.
        """
        if not self._listening:
            return
        if not self._quiet.is_set():
            logger.debug("Heard something while the prompter was speaking; not an answer")
            return
        self._heard.put_nowait(event)

    async def _on_requested(self, event: AnswerRequested) -> None:
        """Something is being worked out; it is worth waiting for."""
        self._requested.set()

    async def _on_offered(self, event: Event) -> None:
        """A reply to the current question was offered, or refused."""
        self._offered.set()

    async def _on_speaking(self, event: PrompterPlaybackStarted) -> None:
        self._quiet.clear()

    async def _on_silent(self, event: Event) -> None:
        self._quiet.set()

    # -- internals ---------------------------------------------------------

    async def _next_utterance(self, deadline: float) -> UtteranceCaptured | None:
        """The next thing said, or nothing once the answer time is up."""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            return await asyncio.wait_for(self._heard.get(), timeout=remaining)
        except TimeoutError:
            return None

    async def _collect(self, first: UtteranceCaptured) -> list[UtteranceCaptured]:
        """Keep listening: a pause inside an answer does not end the answer.

        The segmenter closes an utterance after a silence tuned for a meeting
        phrase, so one spoken answer reaches us as several. Stopping at the first
        of them took half an answer and left the rest to arrive after the next
        question had been asked, where it was recorded as the answer to that one.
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

    def _drain(self) -> None:
        """Forget whatever is queued; it belongs to a turn that is over."""
        while not self._heard.empty():
            self._heard.get_nowait()


async def _happened(event: asyncio.Event, timeout: float) -> bool:
    """Whether the event was set within the time allowed."""
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except TimeoutError:
        return False
    return True
