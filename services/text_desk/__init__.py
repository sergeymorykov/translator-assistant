"""Working with a text that is not part of the conversation."""

from services.text_desk.claude_text_desk import ClaudeTextDesk
from services.text_desk.desk import TextDesk
from services.text_desk.direction import detect_source
from services.text_desk.mock_text_desk import MockTextDesk
from services.text_desk.text_desk_provider import TextDeskProvider

__all__ = [
    "ClaudeTextDesk",
    "MockTextDesk",
    "TextDesk",
    "TextDeskProvider",
    "detect_source",
]
