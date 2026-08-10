"""The interviewer protocol.

Asks one question at a time and is told what was answered, so the next question
can follow from it. Stateless from the caller's side: the whole exchange is
passed in, because a rehearsal that is stopped and restarted should not inherit
half of the previous one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True, kw_only=True)
class Exchange:
    """One question and what the student said back to it."""

    question: str
    answer: str = ""

    @property
    def is_answered(self) -> bool:
        """Whether the student has said anything to it yet."""
        return bool(self.answer.strip())


@runtime_checkable
class InterviewerProvider(Protocol):
    """Plays the other participant, so answering can be rehearsed."""

    async def ask(self, *, brief: str, asked: tuple[Exchange, ...]) -> str:
        """The next question in English.

        ``brief`` is what the student wrote about the meeting - the topic to ask
        about. ``asked`` is everything so far, so the interviewer can follow up
        on the last answer and avoid repeating itself. An empty string means it
        has nothing more to ask.
        """
        ...

    async def aclose(self) -> None:
        """Release the underlying connection."""
        ...
