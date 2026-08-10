"""Which way a pasted text has to be translated.

Decided from the text rather than asked for. The user pastes a passage and
presses one button; a language selector would be one more thing to get wrong in
the middle of a meeting, and the application only handles one pair of languages
anyway.

Counted in words, not in letters. A Russian paper about Computer Science is full
of English terminology - "Мы используем CUDA и OpenMP для backprojection" has
more Latin letters than Cyrillic ones and is plainly Russian - but the prose
around the terms is what the language of a text is, and function words are
short, numerous and never borrowed.
"""

from __future__ import annotations

from core.models.enums import Language

_CYRILLIC = frozenset("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")


def detect_source(text: str) -> Language:
    """The language the text is written in.

    A word counts as Russian as soon as it contains one Cyrillic letter. Ties
    and texts with no words at all count as English, which is the language a
    passage of code, numbers or formulas is surrounded by here.
    """
    cyrillic = latin = 0
    for word in text.split():
        if any(character in _CYRILLIC for character in word):
            cyrillic += 1
        elif any(character.isascii() and character.isalpha() for character in word):
            latin += 1
    return Language.RU if cyrillic > latin else Language.EN
