"""Provider failures.

Providers raise these instead of vendor specific exceptions, so the pipeline can
degrade without knowing which engine is behind a protocol.
"""

from __future__ import annotations

from core.models.health import ServiceKind


class ProviderError(Exception):
    """A provider failed while handling a request."""

    def __init__(self, service: ServiceKind, message: str) -> None:
        super().__init__(f"{service.value}: {message}")
        self.service = service
        self.message = message


class ProviderUnavailableError(ProviderError):
    """A provider cannot serve requests at all: no model, no key, no network."""
