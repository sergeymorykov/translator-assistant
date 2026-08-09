"""Saving a conversation to a file.

The record itself belongs to :class:`~services.conversation.memory.
ConversationMemory`; this module is about turning it into something the user
keeps, and about the file system, which memory has no business knowing about.

Markdown rather than a data format: the reader is the student who was in the
meeting, and what they do with it afterwards is paste it into their notes.

Times are relative to the first turn. Events are stamped with a monotonic clock,
which has no calendar origin - and "seven minutes in" is what a transcript of a
meeting wants anyway.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.conversation import ConversationExported
from core.events.system import ErrorOccurred
from core.events.ui import ConversationExportRequested
from core.models.conversation import ConversationTurn
from core.models.enums import Speaker
from services.conversation.memory import ConversationMemory

logger = logging.getLogger(__name__)

_SPEAKER_LABEL = {Speaker.REMOTE: "Собеседник", Speaker.LOCAL: "Вы"}

_SOURCE = "conversation export"


def render_markdown(turns: tuple[ConversationTurn, ...]) -> str:
    """The conversation as a document, oldest turn first."""
    lines = ["# Диалог", ""]
    if not turns:
        lines.append("_Пока ничего не сказано._")
        return "\n".join(lines) + "\n"
    started = turns[0].created_at
    for turn in turns:
        lines.append(f"### {_offset(turn.created_at - started)} — {_SPEAKER_LABEL[turn.speaker]}")
        lines.append("")
        lines.append(turn.source_text)
        lines.append("")
        if turn.is_translated:
            lines.append(f"> {turn.translated_text}")
        else:
            lines.append("> _перевод недоступен_")
        lines.append("")
        lines.extend(_answer_lines(turn))
    return "\n".join(lines)


def _answer_lines(turn: ConversationTurn) -> list[str]:
    """The reply that was suggested, when one was.

    Kept in the file because after a meeting the useful record is often not the
    question but what was offered as an answer to it.
    """
    if turn.answer is None:
        return []
    return [f"**Предложенный ответ:** {turn.answer.english}", "", f"> {turn.answer.russian}", ""]


def _offset(seconds: float) -> str:
    """Position within the meeting, as mm:ss."""
    whole = max(0, int(seconds))
    return f"{whole // 60:02d}:{whole % 60:02d}"


def default_filename(now: datetime | None = None) -> str:
    """A name that sorts chronologically and never collides within a second."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    return f"conversation_{stamp}.md"


class ConversationExporter:
    """Writes the recorded conversation out when the user asks for it."""

    def __init__(
        self,
        bus: EventBus,
        memory: ConversationMemory,
        *,
        directory: Path = settings.EXPORT_DIR,
    ) -> None:
        self._bus = bus
        self._memory = memory
        self._directory = directory
        self._subscription: Subscription | None = None

    @property
    def directory(self) -> Path:
        """Where exports are written."""
        return self._directory

    def start(self) -> None:
        """Listen for export requests."""
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                ConversationExportRequested, self._on_requested, policy=OverflowPolicy.UNBOUNDED
            )

    def stop(self) -> None:
        """Stop listening."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None

    def export(self, path: Path | None = None) -> Path:
        """Write the conversation and return where it went. Blocking.

        Without a path it goes to the usual place under a generated name; the
        user picking one is what the file dialog is for.
        """
        turns = self._memory.transcript()
        target = path if path is not None else self._directory / default_filename()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_markdown(turns), encoding="utf-8")
        logger.info("Conversation exported to %s (%d turn(s))", target, len(turns))
        return target

    async def _on_requested(self, event: ConversationExportRequested) -> None:
        """Save, and say where it went - or why it did not.

        The write is a few kilobytes, so it stays on the loop rather than paying
        for a thread hop the user would never notice.
        """
        try:
            path = self.export(Path(event.path) if event.path else None)
        except OSError as error:
            logger.warning("Could not export the conversation: %s", error)
            self._bus.publish(
                ErrorOccurred(
                    correlation_id=event.correlation_id,
                    source=_SOURCE,
                    message=str(error),
                    recoverable=True,
                )
            )
            return
        self._bus.publish(
            ConversationExported(
                correlation_id=event.correlation_id,
                path=str(path),
                turns=len(self._memory.transcript()),
            )
        )
