"""Working with a text that is not part of the conversation.

Two jobs on one pasted passage: translate it, or say what it is about. They are
modelled together because they are two ways of understanding the same text and
share everything but the prompt.

Neither is on the meeting's path. Nothing here is spoken, recorded in the
conversation or sent anywhere: the user pastes a text, reads what comes back,
and decides what to do with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum, unique

from core.models.enums import Language


@unique
class TextTool(StrEnum):
    """Which of the two jobs a request or a failure belongs to.

    The two run independently, so a failure has to say which field to put it
    in - the other one may be perfectly fine, or still working.
    """

    TRANSLATION = "translation"
    ANALYSIS = "analysis"


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslatedText:
    """A translated passage and the direction it was translated in.

    The direction is decided from the text rather than asked for, so it is
    reported back: the user has to be able to see that a passage they thought
    was English was read as Russian.
    """

    text: str
    source: Language
    target: Language
