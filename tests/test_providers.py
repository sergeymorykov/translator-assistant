"""Provider protocols and the mock implementations behind them."""

from __future__ import annotations

import pytest

from core.models.conversation import ConversationWindow
from core.models.enums import Language
from services.errors import ProviderUnavailableError
from services.stt import MockSpeechToTextProvider, SpeechToTextProvider
from services.translation import (
    MockTranslationProvider,
    TranslationProvider,
    strip_marker,
)
from services.tts import MockTextToSpeechProvider, TextToSpeechProvider
from tests.conftest import make_frame


def test_mocks_satisfy_their_protocols() -> None:
    assert isinstance(MockSpeechToTextProvider(Language.RU), SpeechToTextProvider)
    assert isinstance(MockTranslationProvider(), TranslationProvider)
    assert isinstance(MockTextToSpeechProvider(), TextToSpeechProvider)


async def test_stt_streams_partials_then_a_final() -> None:
    provider = MockSpeechToTextProvider(Language.RU, transcripts=["как дела сегодня"])
    chunks = [chunk async for chunk in provider.transcribe(make_frame())]
    assert [chunk.is_final for chunk in chunks] == [False, False, True]
    assert chunks[-1].text == "как дела сегодня"
    assert chunks[0].text == "как"


async def test_stt_falls_back_to_describing_the_audio() -> None:
    provider = MockSpeechToTextProvider(Language.EN)
    chunks = [chunk async for chunk in provider.transcribe(make_frame(duration_ms=500))]
    assert "500 ms" in chunks[-1].text


async def test_stt_reports_unavailability() -> None:
    provider = MockSpeechToTextProvider(Language.EN, available=False)
    with pytest.raises(ProviderUnavailableError):
        [chunk async for chunk in provider.transcribe(make_frame())]


async def test_translation_streams_deltas_and_is_reversible() -> None:
    provider = MockTranslationProvider()
    deltas = [
        delta
        async for delta in provider.translate(
            "привет мир",
            source_language=Language.RU,
            target_language=Language.EN,
            context=ConversationWindow(),
        )
    ]
    assert len(deltas) > 1
    text = "".join(deltas)
    assert strip_marker(text) == "привет мир"


async def test_translation_receives_the_context_window() -> None:
    """Context is part of the contract, not an optional extra."""
    provider = MockTranslationProvider()
    window = ConversationWindow()
    async for _ in provider.translate(
        "hi", source_language=Language.EN, target_language=Language.RU, context=window
    ):
        pass
    assert provider.last_context is window


async def test_translation_reports_unavailability() -> None:
    provider = MockTranslationProvider(available=False)
    with pytest.raises(ProviderUnavailableError):
        async for _ in provider.translate(
            "hi",
            source_language=Language.EN,
            target_language=Language.RU,
            context=ConversationWindow(),
        ):
            pass


async def test_tts_streams_many_chunks_not_one_file() -> None:
    """Streaming synthesis is an architectural requirement, so it is asserted."""
    provider = MockTextToSpeechProvider()
    frames = [frame async for frame in provider.synthesize("a fairly long english sentence")]
    assert len(frames) > 5, "synthesis must stream, not return the whole phrase at once"
    assert all(frame.duration_ms <= 20.0 for frame in frames)


async def test_tts_first_chunk_arrives_long_before_the_end() -> None:
    """Playback can start on the first chunk, which is what the budget needs."""
    provider = MockTextToSpeechProvider()
    stream = provider.synthesize("some english text to pronounce")
    first = await anext(stream)
    remaining = [frame async for frame in stream]
    assert first.duration_ms < sum(frame.duration_ms for frame in remaining)


async def test_tts_speed_shortens_the_audio() -> None:
    provider = MockTextToSpeechProvider()
    normal = [f async for f in provider.synthesize("hello there")]
    fast = [f async for f in provider.synthesize("hello there", speed=2.0)]
    assert sum(f.duration_ms for f in fast) < sum(f.duration_ms for f in normal)


async def test_tts_rejects_invalid_speed() -> None:
    provider = MockTextToSpeechProvider()
    with pytest.raises(ValueError, match="speed"):
        [f async for f in provider.synthesize("hi", speed=0.0)]


async def test_tts_reports_unavailability() -> None:
    provider = MockTextToSpeechProvider(available=False)
    with pytest.raises(ProviderUnavailableError):
        [f async for f in provider.synthesize("hi")]


async def test_closed_provider_becomes_unavailable() -> None:
    provider = MockSpeechToTextProvider(Language.EN)
    await provider.aclose()
    with pytest.raises(ProviderUnavailableError):
        [chunk async for chunk in provider.transcribe(make_frame())]
