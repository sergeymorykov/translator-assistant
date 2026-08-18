"""The text desk: two tools over a text the user pasted.

It is deliberately outside both pipelines. A pasted passage is not an utterance:
nothing waits for it, it is not measured against the latency budget, and it is
never spoken, recorded or sent anywhere.

Each request runs as its own task rather than inside the bus handler. A passage
takes tens of seconds, and awaiting that in a handler would hold the subscriber
queue - the meeting would stop being translated while a text is being read.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from config import credentials, settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.text_desk import (
    TextAnalysisRequested,
    TextAnalyzed,
    TextDeskFailed,
    TextTranslated,
    TextTranslationRequested,
)
from core.models.text_desk import TextTool
from services.errors import ProviderError
from services.text_desk.text_desk_provider import TextDeskProvider

logger = logging.getLogger(__name__)

_NOT_CONFIGURED = (
    f"no API key. Put a {credentials.ENV_FILE.name} file next to the application, "
    f"in {credentials.ENV_FILE.parent}"
)
"""Says what to do, not only what is wrong.

"The endpoint is not configured" is true and useless: the user then has the same
question they started with. It is the first thing anyone meets in a fresh build,
where the key file is the one thing the build deliberately does not carry.
"""

_NO_TEXT = "there is no text to work on"

Work = Coroutine[Any, Any, None]


class TextDesk:
    """Answers the two text tools, one request at a time each."""

    def __init__(
        self,
        bus: EventBus,
        *,
        provider: TextDeskProvider | None,
        max_chars: int = settings.TEXT_DESK_MAX_CHARS,
    ) -> None:
        self._bus = bus
        self._provider = provider
        """None when no endpoint is configured. The desk still answers - saying
        it cannot work is a result the interface can show, where a button that
        does nothing is not."""
        self._max_chars = max_chars
        self._tasks: dict[TextTool, asyncio.Task[None]] = {}
        self._subscriptions: list[Subscription] = []

    def start(self) -> None:
        """Listen for texts to work on."""
        if self._subscriptions:
            return
        keep = OverflowPolicy.UNBOUNDED
        self._subscriptions = [
            self._bus.subscribe(TextTranslationRequested, self._on_translate, policy=keep),
            self._bus.subscribe(TextAnalysisRequested, self._on_analyze, policy=keep),
        ]

    def stop(self) -> None:
        """Unsubscribe and abandon whatever is in progress."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()
        for task in self._tasks.values():
            if not task.done():
                task.cancel()
        self._tasks.clear()

    # -- handlers ----------------------------------------------------------

    async def _on_translate(self, event: TextTranslationRequested) -> None:
        self._accept(TextTool.TRANSLATION, event.text, self._translate)

    async def _on_analyze(self, event: TextAnalysisRequested) -> None:
        self._accept(TextTool.ANALYSIS, event.text, self._analyze)

    # -- the work ----------------------------------------------------------

    async def _translate(self, provider: TextDeskProvider, text: str) -> None:
        self._bus.publish(TextTranslated(translation=await provider.translate(text)))

    async def _analyze(self, provider: TextDeskProvider, text: str) -> None:
        self._bus.publish(TextAnalyzed(analysis=await provider.analyze(text)))

    # -- internals ---------------------------------------------------------

    def _accept(
        self,
        tool: TextTool,
        text: str,
        work: Callable[[TextDeskProvider, str], Work],
    ) -> None:
        """Check the request, then run it in the background."""
        request = self._prepare(tool, text)
        if request is None:
            return
        provider, prepared = request
        self._spawn(tool, work(provider, prepared))

    def _prepare(self, tool: TextTool, text: str) -> tuple[TextDeskProvider, str] | None:
        """The provider and the text to send, or nothing and a reason why."""
        if self._provider is None:
            self._fail(tool, _NOT_CONFIGURED)
            return None
        trimmed = text.strip()
        if not trimmed:
            self._fail(tool, _NO_TEXT)
            return None
        if len(trimmed) > self._max_chars:
            logger.warning("The text was cut to %d characters", self._max_chars)
            trimmed = trimmed[: self._max_chars].rstrip()
        return self._provider, trimmed

    def _spawn(self, tool: TextTool, work: Work) -> None:
        """One request per tool: a new one replaces the one being waited for."""
        running = self._tasks.get(tool)
        if running is not None and not running.done():
            logger.info("Replacing the %s already in progress", tool.value)
            running.cancel()
        self._tasks[tool] = asyncio.create_task(
            self._guarded(tool, work), name=f"text-desk:{tool.value}"
        )

    async def _guarded(self, tool: TextTool, work: Work) -> None:
        """Turn any failure into a message in the field that was waiting."""
        try:
            await work
        except asyncio.CancelledError:
            raise
        except ProviderError as error:
            logger.warning("The %s failed: %s", tool.value, error.message)
            self._fail(tool, error.message)
        except Exception as error:
            logger.exception("The %s failed unexpectedly", tool.value)
            self._fail(tool, f"{type(error).__name__}: {error}")

    def _fail(self, tool: TextTool, reason: str) -> None:
        self._bus.publish(TextDeskFailed(tool=tool, reason=reason))
