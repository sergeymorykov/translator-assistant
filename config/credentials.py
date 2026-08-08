"""Credentials for external services.

Secrets are read from the environment, optionally seeded from a local ``.env``
file that is never committed. Nothing here ever returns a secret in a log line
or an error message - a failure says which variable is missing, not what it
contains.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)

ENV_FILE = settings.ROOT_DIR / ".env"

API_KEY_VARIABLE = "TRANSLATOR_API_KEY"
BASE_URL_VARIABLE = "TRANSLATOR_API_BASE_URL"

_loaded = False


class MissingCredentialError(RuntimeError):
    """A required secret is not configured."""

    def __init__(self, variable: str) -> None:
        super().__init__(
            f"{variable} is not set. Put it in {ENV_FILE.name} or the environment."
        )
        self.variable = variable


def load_env_file(path: Path = ENV_FILE) -> int:
    """Seed the environment from a ``KEY=value`` file. Returns how many were set.

    Existing environment variables win, so a shell export always overrides the
    file. Reading it is idempotent.
    """
    global _loaded
    if _loaded or not path.is_file():
        return 0
    _loaded = True
    applied = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#") or "=" not in entry:
            continue
        name, _, raw = entry.partition("=")
        name = name.strip()
        value = raw.strip().strip('"').strip("'")
        if name and name not in os.environ:
            os.environ[name] = value
            applied += 1
    logger.debug("Loaded %d value(s) from %s", applied, path.name)
    return applied


def api_key() -> str:
    """The translation API key. Raises when it is not configured."""
    return _required(API_KEY_VARIABLE)


def base_url() -> str:
    """The translation API endpoint. Raises when it is not configured."""
    return _required(BASE_URL_VARIABLE)


def is_configured() -> bool:
    """Whether translation can be used at all."""
    load_env_file()
    return bool(os.environ.get(API_KEY_VARIABLE) and os.environ.get(BASE_URL_VARIABLE))


def _required(variable: str) -> str:
    load_env_file()
    value = os.environ.get(variable, "").strip()
    if not value:
        raise MissingCredentialError(variable)
    return value
