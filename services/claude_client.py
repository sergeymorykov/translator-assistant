"""The Anthropic client both the translator and the answerer talk through.

Building it imports the vendor package and constructs an HTTP client, which
together take over two seconds of uninterruptible work - measured here at 1453 ms
and 890 ms. That is why it is built once, off the event loop, before the first
phrase rather than during it.
"""

from __future__ import annotations

from typing import Any

from config import credentials
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError


def build_client(*, timeout: float, service: ServiceKind) -> Any:
    """Construct the client, or say which service is unavailable and why.

    ``service`` only decides how a failure is reported: a missing key must
    degrade the stage that needed it, not the application.
    """
    try:
        from anthropic import AsyncAnthropic

        return AsyncAnthropic(
            base_url=credentials.base_url(),
            api_key=credentials.api_key(),
            timeout=timeout,
            max_retries=1,
        )
    except credentials.MissingCredentialError as error:
        raise ProviderUnavailableError(service, str(error)) from error
    except Exception as error:
        raise ProviderUnavailableError(service, f"client unavailable: {error}") from error
