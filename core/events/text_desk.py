"""Text desk events. Global: they belong to no pipeline.

A pasted text is not an utterance. It has no correlation with anything spoken,
it is not measured against the latency budget, and it never reaches the meeting
or the conversation record - which is why these events carry no pipeline and are
handled outside both of them.

The two tools are asked for and answered separately, so one can be waiting while
the other is being read, and a failure of one leaves the other alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.events.base import Event
from core.models.text_desk import TextTool, TranslatedText


@dataclass(frozen=True, slots=True, kw_only=True)
class TextTranslationRequested(Event):
    """The user pasted a text and asked for it in the other language."""

    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TextTranslated(Event):
    """The translation, and which way round it was done."""

    translation: TranslatedText


@dataclass(frozen=True, slots=True, kw_only=True)
class TextAnalysisRequested(Event):
    """The user pasted a text and asked what it is about."""

    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TextAnalyzed(Event):
    """The questions the text deals with and the author's positions on them."""

    analysis: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TextDeskFailed(Event):
    """One of the two tools could not answer, and why.

    Named rather than general: the two run independently, so the interface has
    to know which of the two fields to put the message in.
    """

    tool: TextTool
    reason: str
