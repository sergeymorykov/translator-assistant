"""Piper provider: streaming, tempo, resampling and failure handling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from pathlib import Path
from typing import Any, cast

import pytest

from config import settings
from core.models.audio import AudioFrame
from core.models.enums import Language
from core.models.speech import WordMark
from services.errors import ProviderError, ProviderUnavailableError
from services.tts import PiperTextToSpeechProvider, TextToSpeechProvider
from services.tts.voice_pool import PiperVoicePool, VoiceSpec
from tests.fake_tts import PIPER_RATE, FakeAudioChunk, FakePool, FakeVoice, tone_pcm


def _provider(voice: FakeVoice | None = None, **kwargs: Any) -> PiperTextToSpeechProvider:
    return PiperTextToSpeechProvider(FakePool(voice), **kwargs)


# -- protocol and streaming ------------------------------------------------


def test_satisfies_the_protocol() -> None:
    assert isinstance(_provider(), TextToSpeechProvider)


def test_it_speaks_english() -> None:
    assert _provider().language is Language.EN


async def test_a_sentence_is_streamed_as_playback_blocks() -> None:
    """Playback starts on the first block, never after the whole phrase."""
    provider = _provider(FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE))]))

    frames = [frame async for frame in provider.synthesize("hello there")]

    assert len(frames) > 20
    assert all(frame.sample_rate == settings.AUDIO_SAMPLE_RATE for frame in frames)


async def test_the_first_block_arrives_long_before_the_end() -> None:
    provider = _provider(FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE))]))

    stream = provider.synthesize("hello there")
    first = await anext(stream)
    remaining = [frame async for frame in stream]

    assert first.duration_ms < sum(frame.duration_ms for frame in remaining)


async def test_several_sentences_join_into_one_phrase() -> None:
    provider = _provider(
        FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE // 2)) for _ in range(3)])
    )

    frames = [frame async for frame in provider.synthesize("One. Two. Three.")]

    assert sum(frame.duration_ms for frame in frames) == pytest.approx(1500.0, abs=5.0)


async def test_the_voice_rate_is_converted_to_the_playback_rate() -> None:
    """Piper speaks at 22.05 kHz and the monitor output is opened at 16 kHz."""
    provider = _provider(FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE))]))

    frames = [frame async for frame in provider.synthesize("hello")]

    assert sum(frame.duration_ms for frame in frames) == pytest.approx(1000.0, abs=5.0)


async def test_a_stereo_voice_is_mixed_down() -> None:
    stereo = FakeAudioChunk(tone_pcm(2 * PIPER_RATE), sample_channels=2)
    provider = _provider(FakeVoice([stereo]))

    frames = [frame async for frame in provider.synthesize("hello")]

    assert all(frame.channels == 1 for frame in frames)
    assert sum(frame.duration_ms for frame in frames) == pytest.approx(1000.0, abs=5.0)


async def test_empty_text_produces_no_audio() -> None:
    voice = FakeVoice()
    provider = _provider(voice)

    frames = [frame async for frame in provider.synthesize("   ")]

    assert frames == []
    assert not voice.calls, "the voice must not be woken up for nothing"


# -- word timings ----------------------------------------------------------


async def test_the_words_are_placed_over_the_measured_audio() -> None:
    """The voice reports phoneme groups that do not line up with the words, so
    the marks come from the duration it actually produced."""
    phrase = "one two three"
    provider = _provider(FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE))]))
    marks: list[WordMark] = []

    frames = [f async for f in provider.synthesize(phrase, on_mark=marks.append)]

    audio_ms = sum(frame.duration_ms for frame in frames)
    assert [mark.text_of(phrase) for mark in marks] == ["one", "two", "three"]
    assert marks[0].offset_ms == pytest.approx(0.0)
    assert marks[-1].end_ms == pytest.approx(audio_ms)


async def test_no_marks_are_offered_for_silence() -> None:
    provider = _provider(FakeVoice([]))
    marks: list[WordMark] = []

    [f async for f in provider.synthesize("one two", on_mark=marks.append)]

    assert not marks


async def test_synthesis_works_without_anyone_asking_for_marks() -> None:
    provider = _provider()

    frames = [frame async for frame in provider.synthesize("one two")]

    assert frames


# -- tempo -----------------------------------------------------------------


async def test_speed_is_passed_to_the_voice_as_a_length_scale() -> None:
    """Piper scales duration, so a faster prompt is a shorter length scale."""
    voice = FakeVoice()
    provider = _provider(voice)

    [frame async for frame in provider.synthesize("hello", speed=2.0)]

    assert voice.calls[0]["syn_config"].length_scale == pytest.approx(0.5)


async def test_the_default_speed_is_the_voice_own_tempo() -> None:
    voice = FakeVoice()
    provider = _provider(voice)

    [frame async for frame in provider.synthesize("hello")]

    assert voice.calls[0]["syn_config"].length_scale == pytest.approx(1.0)


async def test_an_impossible_speed_is_refused() -> None:
    provider = _provider()
    with pytest.raises(ValueError, match="speed"):
        [frame async for frame in provider.synthesize("hello", speed=0.0)]


# -- failures --------------------------------------------------------------


async def test_a_missing_voice_is_a_provider_failure() -> None:
    provider = PiperTextToSpeechProvider(FakePool(error="no voice"))

    with pytest.raises(ProviderUnavailableError):
        [frame async for frame in provider.synthesize("hello")]


async def test_an_engine_crash_becomes_a_provider_failure() -> None:
    """Vendor exceptions must not reach the pipeline unchanged."""
    provider = _provider(FakeVoice(fail=True))

    with pytest.raises(ProviderError):
        [frame async for frame in provider.synthesize("hello")]


async def test_preload_reports_failure_without_raising() -> None:
    provider = PiperTextToSpeechProvider(FakePool(error="no voice"))
    assert await provider.preload() is False


async def test_preload_succeeds_on_a_working_voice() -> None:
    assert await _provider().preload() is True


async def test_a_closed_provider_refuses_work() -> None:
    provider = _provider()
    await provider.aclose()

    with pytest.raises(ProviderUnavailableError):
        [frame async for frame in provider.synthesize("hello")]


async def test_a_consumer_may_stop_early() -> None:
    """Barge-in abandons the stream mid-phrase; the thread must not be stranded."""
    provider = _provider(FakeVoice([FakeAudioChunk(tone_pcm(PIPER_RATE))]))

    stream = cast(AsyncGenerator[AudioFrame, None], provider.synthesize("a long phrase"))
    async with aclosing(stream):
        first = await anext(stream)

    assert first.frame_count > 0
    frames = [frame async for frame in provider.synthesize("another phrase")]
    assert frames, "a fresh stream still works"


async def test_synthesis_does_not_block_the_loop() -> None:
    """The interface must stay responsive while a phrase is being spoken."""
    ticks = 0

    class SlowVoice(FakeVoice):
        def synthesize(self, text: str, syn_config: Any = None) -> list[FakeAudioChunk]:
            import time

            time.sleep(0.2)
            return [FakeAudioChunk(tone_pcm(1024))]

    provider = _provider(SlowVoice())

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(tick())
    [frame async for frame in provider.synthesize("hello")]
    ticker.cancel()

    assert ticks > 5, "the loop was blocked while the voice was working"


# -- the voice on disk -----------------------------------------------------


def spec_in(directory: Path) -> VoiceSpec:
    """A voice that would live in a directory of the test's own."""
    return VoiceSpec(name="en_US-test-medium", directory=directory)


def write(spec: VoiceSpec, *, model: bool = True, config: bool = True) -> None:
    """Put as much of the voice on disk as the test wants there."""
    spec.directory.mkdir(parents=True, exist_ok=True)
    if model:
        spec.model_path.write_bytes(b"onnx")
    if config:
        spec.config_path.write_text("{}", encoding="utf-8")


def test_a_whole_voice_is_not_downloaded_again(tmp_path: Path) -> None:
    spec = spec_in(tmp_path)
    write(spec)

    assert PiperVoicePool(spec)._ensure_downloaded() == spec.model_path


def test_half_a_voice_is_not_a_voice(tmp_path: Path) -> None:
    """An interrupted download leaves the model without its settings."""
    spec = spec_in(tmp_path)
    write(spec, config=False)

    assert not spec.is_downloaded()


def test_half_a_voice_is_thrown_away_and_fetched_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Judging by the model alone made an interrupted download permanent."""
    import piper.download_voices

    spec = spec_in(tmp_path)
    write(spec, config=False)
    downloads: list[str] = []

    def fake_download(name: str, directory: Path) -> None:
        downloads.append(name)
        write(spec)

    monkeypatch.setattr(piper.download_voices, "download_voice", fake_download)

    assert PiperVoicePool(spec)._ensure_downloaded() == spec.model_path
    assert downloads == [spec.name]


def test_a_download_that_leaves_half_a_voice_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Better to say so than to fail on the missing file at every phrase."""
    import piper.download_voices

    spec = spec_in(tmp_path)

    def fake_download(name: str, directory: Path) -> None:
        write(spec, config=False)

    monkeypatch.setattr(piper.download_voices, "download_voice", fake_download)

    with pytest.raises(ProviderUnavailableError, match="incomplete"):
        PiperVoicePool(spec)._ensure_downloaded()
