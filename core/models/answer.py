"""A suggested reply to what the other participant asked.

The user reads it out loud, so it exists in both languages at once: the English
is what they say, the Russian is how they check that it says what they mean
before saying it. Generating one and translating the other would cost a second
round trip, and the endpoint already spends seconds on the first.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class SuggestedAnswer:
    """What to say back, in the language spoken and the language understood."""

    english: str
    russian: str

    @property
    def is_empty(self) -> bool:
        """True when there was nothing to answer.

        Not every remote turn is a question - "sure", "go on", "that makes
        sense" are not - and suggesting a reply to those would put words in the
        user's mouth for no reason.
        """
        return not self.english.strip()
