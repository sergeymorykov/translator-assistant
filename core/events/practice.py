"""Rehearsal events.

Practice is a third mode, not a third pipeline: the questions travel through the
inbound one as if the other participant had asked them, so everything already
built - translation, the suggested reply, the log - works unchanged.

What is new is the direction of listening. In a meeting the user speaks Russian
and the assistant translates it; in rehearsal the user answers in English,
because answering in English is the thing being practised.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event


@dataclass(frozen=True, slots=True, kw_only=True)
class PracticeStartRequested(Event):
    """The user asked to be interviewed."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PracticeStopRequested(Event):
    """The user asked to stop."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PracticeStateChanged(Event):
    """Whether a rehearsal is running.

    The controller listens: while it is, the user's speech belongs to the
    rehearsal and must not be translated as a phrase said in a meeting.
    """

    running: bool
    reason: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class PracticeQuestionAsked(Event):
    """The interviewer asked something."""

    question: str
    index: int


@dataclass(frozen=True, slots=True, kw_only=True)
class PracticeAnswerHeard(Event):
    """What the user actually said back, recognized as English."""

    answer: str
    confidence: float


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentSpeaking(Event):
    """The interviewer's voice is audible, or has stopped being.

    The gate follows this as it follows the prompter: the microphone would
    otherwise hear the question and record it as the user's answer.
    """

    speaking: bool
