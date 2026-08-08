"""Saving the conversation: what goes into the file and what the user is told."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import cast

import pytest

from core.event_bus import EventBus
from core.events.base import PipelineId, new_correlation_id
from core.events.conversation import ConversationExported
from core.events.system import ErrorOccurred
from core.events.ui import ConversationClearRequested, ConversationExportRequested
from core.models.conversation import ConversationTurn
from core.models.enums import Language, Speaker
from services.conversation import ConversationExporter, ConversationMemory, render_markdown
from tests.conftest import Recorder, SignalSpy, record_all
from tests.test_conversation_memory import completed
from ui.event_bridge import EventBridge


def turn(
    speaker: Speaker,
    source: str,
    translation: str,
    *,
    created_at: float = 0.0,
) -> ConversationTurn:
    """One recorded turn, placed on the monotonic clock."""
    return ConversationTurn(
        correlation_id=new_correlation_id(),
        speaker=speaker,
        source_text=source,
        translated_text=translation,
        source_language=Language.EN,
        target_language=Language.RU,
        confidence=0.9,
        created_at=created_at,
    )


# -- the document ----------------------------------------------------------


def test_both_speakers_appear_with_their_translations() -> None:
    document = render_markdown(
        (
            turn(Speaker.REMOTE, "how are you", "как дела"),
            turn(Speaker.LOCAL, "всё хорошо", "I am fine", created_at=12.0),
        )
    )

    assert "Собеседник" in document and "Вы" in document
    assert "how are you" in document and "как дела" in document
    assert "всё хорошо" in document and "I am fine" in document


def test_turns_are_placed_along_the_meeting() -> None:
    """The clock is monotonic and has no calendar origin, so times are offsets."""
    document = render_markdown(
        (
            turn(Speaker.REMOTE, "first", "первая", created_at=1000.0),
            turn(Speaker.LOCAL, "later", "позже", created_at=1000.0 + 125.0),
        )
    )

    assert "00:00" in document
    assert "02:05" in document


def test_an_untranslated_turn_is_marked_as_such() -> None:
    """Degraded mode put the original text in both fields; the file must say so."""
    document = render_markdown((turn(Speaker.REMOTE, "same text", "same text"),))

    assert "перевод недоступен" in document
    assert document.count("same text") == 1


def test_an_empty_conversation_still_produces_a_document() -> None:
    document = render_markdown(())
    assert document.strip()


def test_the_file_name_sorts_chronologically() -> None:
    from services.conversation.export import default_filename

    name = default_filename(datetime(2026, 8, 8, 14, 30, 5))

    assert name == "conversation_2026-08-08_14-30-05.md"


# -- writing it out --------------------------------------------------------


@pytest.fixture
async def exported(bus: EventBus, tmp_path: Path) -> tuple[ConversationExporter, Recorder]:
    """An exporter writing into a temporary directory, with the bus recorded."""
    memory = ConversationMemory(bus, size=3)
    memory.start()
    listener = record_all(bus)
    exporter = ConversationExporter(bus, memory, directory=tmp_path / "out")
    exporter.start()
    return exporter, listener


async def test_the_whole_conversation_is_written_not_just_the_window(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder]
) -> None:
    """The window is short on purpose; the file is the meeting."""
    _, listener = exported
    for index in range(6):
        bus.publish(completed(PipelineId.INBOUND, f"phrase {index}", f"фраза {index}"))
    await bus.drain()

    bus.publish(ConversationExportRequested())
    await bus.drain()

    written = cast(list[ConversationExported], listener.of(ConversationExported))
    assert len(written) == 1
    assert written[0].turns == 6
    document = Path(written[0].path).read_text(encoding="utf-8")
    assert "phrase 0" in document, "the window would have dropped the first turns"
    assert "phrase 5" in document


async def test_the_export_says_where_it_went(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder]
) -> None:
    exporter, listener = exported
    bus.publish(ConversationExportRequested())
    await bus.drain()

    written = cast(list[ConversationExported], listener.of(ConversationExported))
    path = Path(written[0].path)
    assert path.is_file()
    assert path.parent == exporter.directory


async def test_the_directory_is_created_on_demand(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder]
) -> None:
    exporter, _ = exported
    assert not exporter.directory.exists()

    bus.publish(ConversationExportRequested())
    await bus.drain()

    assert exporter.directory.is_dir()


async def test_clearing_the_conversation_empties_the_file_too(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder]
) -> None:
    _, listener = exported
    bus.publish(completed(PipelineId.INBOUND, "before", "до"))
    await bus.drain()
    bus.publish(ConversationClearRequested())
    await bus.drain()

    bus.publish(ConversationExportRequested())
    await bus.drain()

    written = cast(list[ConversationExported], listener.of(ConversationExported))
    assert written[0].turns == 0
    assert "before" not in Path(written[0].path).read_text(encoding="utf-8")


async def test_a_chosen_destination_is_used_instead_of_the_default(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder], tmp_path: Path
) -> None:
    exporter, listener = exported
    chosen = tmp_path / "notes" / "meeting.md"

    bus.publish(ConversationExportRequested(path=str(chosen)))
    await bus.drain()

    written = cast(list[ConversationExported], listener.of(ConversationExported))
    assert Path(written[0].path) == chosen
    assert chosen.is_file(), "a directory the user names must be created for them"
    assert not exporter.directory.exists(), "the default place is left untouched"


async def test_an_empty_destination_still_means_the_usual_place(
    bus: EventBus, exported: tuple[ConversationExporter, Recorder]
) -> None:
    """The plain button asks for nothing, and must not need to."""
    exporter, listener = exported

    bus.publish(ConversationExportRequested(path=""))
    await bus.drain()

    written = cast(list[ConversationExported], listener.of(ConversationExported))
    assert Path(written[0].path).parent == exporter.directory


async def test_a_failed_write_is_reported_like_any_other_failure(
    bus: EventBus, tmp_path: Path
) -> None:
    """Losing an export must not look different from losing anything else."""
    memory = ConversationMemory(bus)
    memory.start()
    listener = record_all(bus)
    # A file where the directory should be: creating it can only fail.
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    ConversationExporter(bus, memory, directory=blocked).start()

    bus.publish(ConversationExportRequested())
    await bus.drain()

    errors = cast(list[ErrorOccurred], listener.of(ErrorOccurred))
    assert len(errors) == 1
    assert errors[0].recoverable
    assert not listener.of(ConversationExported)


# -- the interface ---------------------------------------------------------


async def test_the_bridge_reports_the_export(bus: EventBus, bridge: EventBridge) -> None:
    spy = SignalSpy()
    bridge.conversation_exported.connect(spy)

    bus.publish(ConversationExported(path="C:/out/conversation.md", turns=4))
    await bus.drain()

    assert spy.last == ("C:/out/conversation.md", 4)


def test_the_panel_shows_where_the_file_went(qt_app: object) -> None:
    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    panel.show_exported("C:/out/conversation.md", 4)

    assert "C:/out/conversation.md" in panel._status.text()

    panel.clear()
    assert panel._status.text() == ""


def test_the_plain_button_asks_for_the_usual_place(qt_app: object) -> None:
    """One click mid-meeting, with no dialog in the way."""
    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    spy = SignalSpy()
    panel.export_requested.connect(spy)

    panel._export.click()

    assert spy.last == ("",)


def test_a_cancelled_dialog_asks_for_nothing(qt_app: object, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QFileDialog

    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    spy = SignalSpy()
    panel.export_requested.connect(spy)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))

    panel._export_as.click()

    assert not spy.calls


def test_a_chosen_file_is_passed_on(qt_app: object, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QFileDialog

    from ui.panels.conversation_panel import ConversationPanel

    panel = ConversationPanel()
    spy = SignalSpy()
    panel.export_requested.connect(spy)
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a, **k: ("C:/notes/meeting.md", "")
    )

    panel._export_as.click()

    assert spy.last == ("C:/notes/meeting.md",)
