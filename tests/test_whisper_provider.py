"""Whisper provider: streaming, confidence and failure handling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, cast

import pytest

from core.models.audio import AudioFrame, SampleFormat
from core.models.enums import Language
from services.errors import ProviderError, ProviderUnavailableError
from services.stt import SpeechToTextProvider, TranscriptChunk
from services.stt.whisper_provider import WhisperSpeechToTextProvider
from tests.fake_audio import RATE
from tests.fake_whisper import FakeModel, FakePool, FakeSegment, speech_frame

# -- protocol and streaming ------------------------------------------------


def test_satisfies_the_protocol() -> None:
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool())
    assert isinstance(provider, SpeechToTextProvider)


async def test_each_segment_becomes_a_partial_transcript() -> None:
    pool = FakePool(FakeModel([FakeSegment("hello"), FakeSegment("how are you")]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert [c.is_final for c in chunks] == [False, False, True]
    assert chunks[-1].text == "hello how are you"


async def test_the_language_is_passed_to_the_model() -> None:
    """One model serves both pipelines, so the language must come per call."""
    model = FakeModel([FakeSegment("привет")])
    provider = WhisperSpeechToTextProvider(Language.RU, FakePool(model))

    [chunk async for chunk in provider.transcribe(speech_frame())]

    assert model.calls[0]["language"] == "ru"


async def test_empty_segments_are_skipped() -> None:
    pool = FakePool(FakeModel([FakeSegment("  "), FakeSegment("real words")]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].text == "real words"


async def test_silence_produces_an_empty_final_transcript() -> None:
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(FakeModel([])))

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert len(chunks) == 1
    assert chunks[0].is_final
    assert chunks[0].text == ""


async def test_an_empty_frame_is_not_sent_to_the_model() -> None:
    model = FakeModel([FakeSegment("should not happen")])
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(model))
    empty = AudioFrame(
        samples=b"", sample_rate=RATE, channels=1,
        sample_format=SampleFormat.INT16, timestamp=0.0,
    )

    chunks = [chunk async for chunk in provider.transcribe(empty)]

    assert len(chunks) == 1 and chunks[0].text == ""
    assert not model.calls


# -- confidence ------------------------------------------------------------


async def test_confidence_comes_from_the_model() -> None:
    pool = FakePool(FakeModel([FakeSegment("clear", avg_logprob=-0.1)]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert 0.8 < chunks[-1].confidence <= 1.0


async def test_a_poor_segment_lowers_confidence() -> None:
    clear_provider = WhisperSpeechToTextProvider(
        Language.EN, FakePool(FakeModel([FakeSegment("clear", avg_logprob=-0.1)]))
    )
    poor_provider = WhisperSpeechToTextProvider(
        Language.EN, FakePool(FakeModel([FakeSegment("mumble", avg_logprob=-2.0)]))
    )

    clear = [c async for c in clear_provider.transcribe(speech_frame())]
    unclear = [c async for c in poor_provider.transcribe(speech_frame())]

    assert unclear[-1].confidence < clear[-1].confidence


async def test_probable_non_speech_is_reported_as_unreliable() -> None:
    pool = FakePool(FakeModel([FakeSegment("hm", avg_logprob=-0.1, no_speech_prob=0.95)]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].confidence < 0.1


async def test_the_worst_segment_decides_the_confidence() -> None:
    """A phrase is only as trustworthy as its weakest part."""
    pool = FakePool(
        FakeModel(
            [FakeSegment("clear", avg_logprob=-0.1), FakeSegment("mumble", avg_logprob=-3.0)]
        )
    )
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].confidence < 0.1


# -- failures --------------------------------------------------------------


async def test_a_missing_model_is_a_provider_failure() -> None:
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(error="no model"))

    with pytest.raises(ProviderUnavailableError):
        [chunk async for chunk in provider.transcribe(speech_frame())]


async def test_an_engine_crash_becomes_a_provider_failure() -> None:
    """Vendor exceptions must not reach the pipeline unchanged."""
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(FakeModel([], fail=True)))

    with pytest.raises(ProviderError):
        [chunk async for chunk in provider.transcribe(speech_frame())]


async def test_preload_reports_failure_without_raising() -> None:
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(error="no model"))
    assert await provider.preload() is False


async def test_a_closed_provider_refuses_work() -> None:
    provider = WhisperSpeechToTextProvider(Language.EN, FakePool())
    await provider.aclose()

    with pytest.raises(ProviderUnavailableError):
        [chunk async for chunk in provider.transcribe(speech_frame())]


async def test_a_consumer_may_stop_early() -> None:
    """Barge-in abandons a stream mid-flight; that must not strand the thread.

    Leaving an async generator half-consumed makes Python close it, and a
    generator that awaits while closing raises "ignored GeneratorExit" and hangs
    shutdown.
    """
    pool = FakePool(FakeModel([FakeSegment("one"), FakeSegment("two"), FakeSegment("three")]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    # The protocol promises an iterator; closing is a property of the actual
    # generator, which is exactly what this test is about.
    stream = cast(AsyncGenerator[TranscriptChunk, None], provider.transcribe(speech_frame()))
    async with aclosing(stream):
        first = await anext(stream)

    assert first.text == "one"
    # The generator is closed; a fresh one still works.
    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]
    assert chunks[-1].is_final


async def test_the_final_chunk_ends_the_stream() -> None:
    """Consumers rely on this to drain the stream instead of breaking out."""
    pool = FakePool(FakeModel([FakeSegment("only")]))
    provider = WhisperSpeechToTextProvider(Language.EN, pool)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].is_final
    assert not any(c.is_final for c in chunks[:-1])


async def test_recognition_does_not_block_the_loop() -> None:
    """The interface must stay responsive while a phrase is transcribed."""
    ticks = 0

    class SlowModel(FakeModel):
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Any, Any]:
            import time

            time.sleep(0.2)
            return iter([FakeSegment("done")]), None

    provider = WhisperSpeechToTextProvider(Language.EN, FakePool(SlowModel([])))

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(tick())
    [chunk async for chunk in provider.transcribe(speech_frame())]
    ticker.cancel()

    assert ticks > 5, "the loop was blocked while Whisper was working"
