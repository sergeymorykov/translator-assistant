"""Reading a reply that came back from the configured endpoint.

Two things every caller of it needs, and neither is about translating, answering
or asking: getting the text out of whatever shape the SDK returned, and noticing
that the reply is not the work at all.

The endpoint injects a system prompt of its own and has been seen to answer as
its own persona instead of doing what it was asked. Such a reply is fluent, so
nothing downstream would catch it: it would be shown as a translation, read out
loud as a suggested answer, or asked as an interview question. Each caller
decides what to do about it - the wording of a failure belongs to the stage that
failed - but the recognition of it is the same everywhere.
"""

from __future__ import annotations

from typing import Any

PERSONA_MARKERS = (
    "i can't discuss",
    "i cannot discuss",
    "i'm kiro",
    "i am kiro",
    "i'm an ai assistant",
    "i cannot help with",
)
"""Phrases that mean the reply is the endpoint talking about itself."""


def text_of(reply: Any) -> str:
    """The text of a reply, whatever shape the SDK returned it in."""
    blocks = getattr(reply, "content", None) or []
    return "".join(str(getattr(block, "text", "")) for block in blocks)


def is_persona(text: str) -> bool:
    """Whether the reply is the assistant's own voice rather than the work."""
    lowered = text.lower()
    return any(marker in lowered for marker in PERSONA_MARKERS)
