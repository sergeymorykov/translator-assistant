"""Placing the words of a phrase along its audio.

Engine reported timings were measured and rejected for the local voice: espeak
merges neighbouring short words into one phonetic group - "of the" comes back as
a single group - so a phrase of ten words yields nine, and everything after the
merge highlights the wrong word for the rest of the sentence.

Sharing out the measured duration by word length drifts instead of jumping. A
reader following the prompt tolerates a highlight that is fractionally early or
late; they do not tolerate one that is on the wrong word.

An engine that reports real word timings, as the online one does, does not go
through here at all.
"""

from __future__ import annotations

import re

from core.models.speech import WordMark

_WORD = re.compile(r"\S+")

_MIN_WEIGHT = 1.0
"""Even a one character word takes time to say."""


def spans_of(phrase: str) -> tuple[tuple[int, int], ...]:
    """Character ranges of every word, punctuation kept with its word."""
    return tuple((match.start(), match.end()) for match in _WORD.finditer(phrase))


def lay_out(phrase: str, duration_ms: float) -> tuple[WordMark, ...]:
    """Spread the words of the phrase over its measured duration.

    Longer words are given proportionally more of it, which is a better guess
    than an equal share and costs nothing to compute.
    """
    spans = spans_of(phrase)
    if not spans or duration_ms <= 0:
        return ()
    weights = [max(_MIN_WEIGHT, float(end - start)) for start, end in spans]
    total = sum(weights)
    marks: list[WordMark] = []
    elapsed = 0.0
    for index, ((start, end), weight) in enumerate(zip(spans, weights, strict=True)):
        # The last word absorbs the rounding, so the marks end exactly with the
        # audio instead of a few milliseconds short of it.
        is_last = index == len(spans) - 1
        length = duration_ms - elapsed if is_last else duration_ms * weight / total
        marks.append(
            WordMark(
                index=index,
                start=start,
                end=end,
                offset_ms=elapsed,
                duration_ms=length,
            )
        )
        elapsed += length
    return tuple(marks)


def locate(phrase: str, word: str, *, after: int = 0) -> tuple[int, int] | None:
    """Character range of ``word`` at or after ``after``.

    Used for engines that report which word they are speaking but not where it
    sits in the text. Searching forward from the previous match is what keeps a
    repeated word from resolving to its first occurrence every time.
    """
    if not word:
        return None
    index = phrase.find(word, after)
    if index < 0:
        return None
    return index, index + len(word)
