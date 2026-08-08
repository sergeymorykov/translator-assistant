"""Claude translation provider.

The SDK is replaced by a fake here: what matters is the plumbing — streaming,
the prompt we send, context handling, and refusing replies that are not
translations. Accuracy was measured separately against the live endpoint.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from types import TracebackType
from typing import Any

import pytest

from core.events.base import new_correlation_id
from core.models.conversation import ConversationTurn, ConversationWindow
from core.models.enums import Language, Speaker
from services.errors import ProviderError, ProviderUnavailableError
from services.preloadable import PreloadableProvider
from services.translation.claude_translator import ClaudeTranslationProvider
from services.translation.translator import TranslationProvider


class FakeStream:
    """Stands in for the SDK's streaming context manager."""

    def __init__(self, pieces: list[str], *, error: Exception | None = None) -> None:
        self._pieces = pieces
        self._error = error

    async def __aenter__(self) -> FakeStream:
        if self._error is not None:
            raise self._error
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    @property
    def text_stream(self) -> AsyncIterator[str]:
        async def iterate() -> AsyncIterator[str]:
            for piece in self._pieces:
                yield piece

        return iterate()


class FakeMessages:
    """Records the request and hands back a scripted stream."""

    def __init__(self, pieces: list[str], *, error: Exception | None = None) -> None:
        self._pieces = pieces
        self._error = error
        self.calls: list[dict[str, Any]] = []

    def stream(self, **kwargs: Any) -> FakeStream:
        self.calls.append(kwargs)
        return FakeStream(self._pieces, error=self._error)


class FakeClient:
    """Stands in for AsyncAnthropic."""

    def __init__(self, pieces: list[str], *, error: Exception | None = None) -> None:
        self.messages = FakeMessages(pieces, error=error)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def provider(pieces: list[str], *, error: Exception | None = None) -> tuple[
    ClaudeTranslationProvider, FakeClient
]:
    """A provider wired to a fake client."""
    client = FakeClient(pieces, error=error)
    return ClaudeTranslationProvider(client=client), client


async def collect(
    instance: ClaudeTranslationProvider,
    text: str = "привет",
    *,
    source: Language = Language.RU,
    target: Language = Language.EN,
    context: ConversationWindow | None = None,
) -> list[str]:
    """Run a translation and return the deltas."""
    return [
        delta
        async for delta in instance.translate(
            text,
            source_language=source,
            target_language=target,
            context=context or ConversationWindow(),
        )
    ]


def a_turn(source: str, translated: str) -> ConversationTurn:
    """One remembered turn of the conversation."""
    return ConversationTurn(
        correlation_id=new_correlation_id(),
        speaker=Speaker.REMOTE,
        source_text=source,
        translated_text=translated,
        source_language=Language.EN,
        target_language=Language.RU,
        confidence=0.9,
        created_at=0.0,
    )


# -- protocol and streaming ------------------------------------------------


def test_satisfies_the_protocol() -> None:
    instance, _ = provider(["hello"])
    assert isinstance(instance, TranslationProvider)


async def test_deltas_are_streamed_in_order() -> None:
    instance, _ = provider(["I ", "study ", "computer science."])

    deltas = await collect(instance)

    assert deltas == ["I ", "study ", "computer science."]


async def test_the_model_and_limits_come_from_settings() -> None:
    instance, client = provider(["hi"])

    await collect(instance)

    call = client.messages.calls[0]
    assert call["model"] == instance.model
    assert call["max_tokens"] > 0


# -- prompt ----------------------------------------------------------------


async def test_the_prompt_names_the_direction() -> None:
    instance, client = provider(["hi"])

    await collect(instance, source=Language.EN, target=Language.RU)

    system = client.messages.calls[0]["system"]
    assert "from English into Russian" in system


async def test_the_style_prompt_is_used_unchanged() -> None:
    """There is exactly one style, and it lives in config/prompts.py."""
    from config.prompts import ACADEMIC_TRANSLATION_PROMPT

    instance, client = provider(["hi"])
    await collect(instance)

    assert ACADEMIC_TRANSLATION_PROMPT in client.messages.calls[0]["system"]


async def test_the_utterance_is_sent_to_be_translated() -> None:
    instance, client = provider(["hi"])

    await collect(instance, "я учусь в университете")

    content = client.messages.calls[0]["messages"][0]["content"]
    assert "я учусь в университете" in content


async def test_context_is_included_when_there_is_any() -> None:
    """Without it the model cannot resolve pronouns or terminology."""
    instance, client = provider(["hi"])
    window = ConversationWindow(turns=(a_turn("What is your thesis about?", "О чём работа?"),))

    await collect(instance, "она про распределённые системы", context=window)

    content = client.messages.calls[0]["messages"][0]["content"]
    assert "What is your thesis about?" in content
    assert "do not translate it" in content


async def test_an_empty_context_is_not_mentioned() -> None:
    instance, client = provider(["hi"])

    await collect(instance)

    content = client.messages.calls[0]["messages"][0]["content"]
    assert "Earlier in this conversation" not in content


# -- failures --------------------------------------------------------------


async def test_a_transport_failure_becomes_a_provider_failure() -> None:
    """Vendor exceptions must not reach the pipeline unchanged."""
    instance, _ = provider([], error=RuntimeError("connection reset"))

    with pytest.raises(ProviderError, match="translation failed"):
        await collect(instance)


async def test_an_empty_reply_is_a_failure() -> None:
    instance, _ = provider(["   "])

    with pytest.raises(ProviderError, match="returned nothing"):
        await collect(instance)


async def test_an_assistant_persona_is_rejected() -> None:
    """The endpoint injects its own prompt and can answer instead of translating.

    Accepting that reply would put nonsense on screen and into the conversation
    memory, so it is treated as a failure and the original text is shown.
    """
    instance, _ = provider(["I can't discuss that. ", "I'm Kiro, an AI assistant."])

    with pytest.raises(ProviderError, match="instead of translating"):
        await collect(instance)


async def test_a_normal_translation_is_not_mistaken_for_a_persona() -> None:
    instance, _ = provider(["I cannot attend the meeting tomorrow."])

    deltas = await collect(instance)

    assert deltas == ["I cannot attend the meeting tomorrow."]


async def test_a_closed_provider_refuses_work() -> None:
    instance, client = provider(["hi"])
    await instance.aclose()

    assert client.closed
    with pytest.raises(ProviderUnavailableError):
        await collect(instance)


async def test_a_missing_key_degrades_instead_of_crashing() -> None:
    """No key configured must not stop the application from starting."""
    import os

    from config import credentials

    instance = ClaudeTranslationProvider()
    saved = os.environ.pop(credentials.API_KEY_VARIABLE, None)
    credentials._loaded = True
    try:
        with pytest.raises(ProviderUnavailableError):
            await collect(instance)
        assert await instance.preload() is False, "warming up must not raise either"
    finally:
        if saved is not None:
            os.environ[credentials.API_KEY_VARIABLE] = saved
        credentials._loaded = False


async def test_the_client_is_built_before_the_first_phrase() -> None:
    """Importing the vendor package takes seconds, and it is not interruptible.

    Doing it on the first translation blocks the event loop, and the interface
    stops responding exactly while the user is speaking.
    """
    prepared = FakeClient([])
    instance = ClaudeTranslationProvider(client=prepared)

    ready = await instance.preload()

    assert ready
    assert isinstance(instance, PreloadableProvider)
