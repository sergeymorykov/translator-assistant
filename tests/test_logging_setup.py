"""Logging setup."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest

from core.events.base import PipelineId
from core.events.system import SessionStarted
from core.logging_setup import event_context, log_context, reset_logging, setup_logging


@pytest.fixture(autouse=True)
def clean_logging() -> Iterator[None]:
    """Never leak handlers into other tests."""
    reset_logging()
    yield
    reset_logging()


def test_creates_a_log_file(tmp_path: Path) -> None:
    root = setup_logging(level="INFO", log_dir=tmp_path)
    logging.getLogger("test").info("hello")
    for handler in root.handlers:
        handler.flush()
    assert (tmp_path / "translator-assistant.log").exists()


def test_is_idempotent(tmp_path: Path) -> None:
    """Import order must not be able to duplicate handlers."""
    setup_logging(level="INFO", log_dir=tmp_path)
    first = len(logging.getLogger().handlers)
    setup_logging(level="DEBUG", log_dir=tmp_path)
    assert len(logging.getLogger().handlers) == first


def test_second_call_updates_the_level(tmp_path: Path) -> None:
    setup_logging(level="INFO", log_dir=tmp_path)
    setup_logging(level="WARNING", log_dir=tmp_path)
    assert logging.getLogger().level == logging.WARNING


def test_records_without_context_still_format(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A module that knows nothing about pipelines must still be loggable."""
    setup_logging(level="INFO", log_dir=tmp_path)
    logging.getLogger("plain").info("no context here")
    assert "[-/-]" in capsys.readouterr().err


def test_event_context_carries_pipeline_and_correlation() -> None:
    event = SessionStarted(pipeline=PipelineId.OUTBOUND)
    context = event_context(event)
    assert context["pipeline"] == "outbound"
    assert context["correlation"] == str(event.correlation_id)[:8]


def test_log_context_handles_missing_values() -> None:
    assert log_context(pipeline=None, correlation_id=None) == {"pipeline": "-", "correlation": "-"}


def test_log_context_shortens_the_correlation_id() -> None:
    correlation_id = UUID("12345678-1234-5678-1234-567812345678")
    context = log_context(pipeline=PipelineId.INBOUND, correlation_id=correlation_id)
    assert context == {"pipeline": "inbound", "correlation": "12345678"}
