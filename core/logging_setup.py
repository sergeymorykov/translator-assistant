"""Application logging.

Named ``logging_setup`` rather than ``logging`` so that it never shadows the
standard library module.

Log records carry ``pipeline`` and ``correlation_id`` so that one utterance can
be followed across both pipelines.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Final
from uuid import UUID

from config import settings
from core.events.base import Event, PipelineId

_LOG_FORMAT: Final = (
    "%(asctime)s %(levelname)-8s [%(pipeline)s/%(correlation)s] %(name)s: %(message)s"
)

_DEFAULT_CONTEXT: Final = {"pipeline": "-", "correlation": "-"}

_configured = False


class _ContextFilter(logging.Filter):
    """Fill the pipeline/correlation fields for records that do not set them."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in _DEFAULT_CONTEXT.items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True


def setup_logging(
    *,
    level: str | int = settings.LOG_LEVEL,
    log_dir: Path = settings.LOG_DIR,
) -> logging.Logger:
    """Configure console and rotating file logging once.

    Calling it again only adjusts the level, so importing modules in any order
    cannot duplicate handlers.
    """
    global _configured
    root = logging.getLogger()
    root.setLevel(level)
    if _configured:
        return root

    formatter = logging.Formatter(_LOG_FORMAT)
    context_filter = _ContextFilter()

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(context_filter)
    root.addHandler(console)

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / "translator-assistant.log",
        maxBytes=settings.LOG_FILE_MAX_BYTES,
        backupCount=settings.LOG_FILE_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(context_filter)
    root.addHandler(file_handler)

    _configured = True
    return root


def reset_logging() -> None:
    """Remove the handlers installed by :func:`setup_logging`. For tests."""
    global _configured
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    _configured = False


def event_context(event: Event) -> dict[str, str]:
    """Logging ``extra`` describing the event being processed."""
    return log_context(pipeline=event.pipeline, correlation_id=event.correlation_id)


def log_context(*, pipeline: PipelineId | None, correlation_id: UUID | None) -> dict[str, str]:
    """Logging ``extra`` built from raw values."""
    return {
        "pipeline": "-" if pipeline is None else pipeline.value,
        "correlation": "-" if correlation_id is None else str(correlation_id)[:8],
    }
