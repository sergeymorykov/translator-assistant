"""Where each word of a spoken phrase falls in time.

The user reads the English prompt out loud while the voice pronounces it, so the
interface has to say which word is being spoken right now. That needs two
things: where the word is in the text, and when it is heard.

Positions are character offsets rather than the word itself, because a phrase
repeats words and highlighting the wrong "the" is worse than highlighting none.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class WordMark:
    """One word of a phrase, placed in the text and in the audio."""

    index: int
    """Position of the word in the phrase, counting from zero."""
    start: int
    """Character offset of the first character in the phrase."""
    end: int
    """Character offset just past the last character."""
    offset_ms: float
    """When the word starts, measured from the beginning of the audio."""
    duration_ms: float

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise ValueError("a word must span at least one character")
        if self.index < 0:
            raise ValueError("index must not be negative")
        if self.offset_ms < 0 or self.duration_ms <= 0:
            raise ValueError("a word must occupy a positive stretch of time")

    @property
    def end_ms(self) -> float:
        """When the word stops being the one that is heard."""
        return self.offset_ms + self.duration_ms

    def text_of(self, phrase: str) -> str:
        """The word itself, taken from the phrase it was measured against."""
        return phrase[self.start : self.end]
