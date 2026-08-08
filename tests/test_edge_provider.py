"""Edge provider: MP3 decoding, streaming, tempo and failure handling."""

from __future__ import annotations

import importlib.util
from typing import Any

import pytest

from config import settings
from core.models.enums import Language
from core.models.speech import WordMark
from services.errors import ProviderError, ProviderUnavailableError
from services.tts import EdgeTextToSpeechProvider, TextToSpeechProvider
from tests.fake_mp3 import mp3_tone, split
from tests.fake_tts import FakeVoiceStream, word_boundary


def _provider(
    stream: FakeVoiceStream | None = None, **kwargs: Any
) -> tuple[EdgeTextToSpeechProvider, list[FakeVoiceStream]]:
    """A provider wired to a prepared reply, plus the sessions it opened."""
    sessions: list[FakeVoiceStream] = []

    def factory(text: str, voice: str, rate: str) -> FakeVoiceStream:
        session = stream or FakeVoiceStream(parts=split(mp3_tone(0.5), 8))
        session.rate = rate
        sessions.append(session)
        return session

    return EdgeTextToSpeechProvider(factory=factory, **kwargs), sessions


# -- protocol and streaming ------------------------------------------------


def test_satisfies_the_protocol() -> None:
    provider, _ = _provider()
    assert isinstance(provider, TextToSpeechProvider)


def test_it_speaks_english() -> None:
    provider, _ = _provider()
    assert provider.language is Language.EN


async def test_the_reply_is_decoded_into_playback_blocks() -> None:
    provider, _ = _provider()

    frames = [frame async for frame in provider.synthesize("hello there")]

    assert len(frames) > 5
    assert all(frame.sample_rate == settings.AUDIO_SAMPLE_RATE for frame in frames)
    assert all(frame.channels == 1 for frame in frames)


async def test_the_duration_survives_decoding() -> None:
    """MP3 adds encoder padding, so this is about the order of magnitude."""
    provider, _ = _provider(FakeVoiceStream(parts=split(mp3_tone(1.0), 12)))

    frames = [frame async for frame in provider.synthesize("hello there")]

    assert sum(frame.duration_ms for frame in frames) == pytest.approx(1000.0, abs=100.0)


async def test_the_first_block_arrives_before_the_reply_ends() -> None:
    """Playback starts on the first block, which is what the budget needs."""
    provider, _ = _provider(FakeVoiceStream(parts=split(mp3_tone(1.0), 12)))

    stream = provider.synthesize("hello there")
    first = await anext(stream)
    remaining = [frame async for frame in stream]

    assert first.duration_ms < sum(frame.duration_ms for frame in remaining)


async def test_timing_metadata_is_not_mistaken_for_audio() -> None:
    """The service interleaves word boundaries with the audio parts."""
    provider, _ = _provider(FakeVoiceStream(parts=split(mp3_tone(0.5), 4)))

    frames = [frame async for frame in provider.synthesize("hello there")]

    assert all(not frame.is_empty for frame in frames)


async def test_empty_text_opens_no_connection() -> None:
    provider, sessions = _provider()

    frames = [frame async for frame in provider.synthesize("  ")]

    assert frames == []
    assert not sessions


# -- word timings ----------------------------------------------------------


async def test_the_reported_words_become_marks() -> None:
    """The service knows exactly when it says each word, so nothing is guessed."""
    phrase = "one two three"
    session = FakeVoiceStream(
        parts=split(mp3_tone(0.5), 4),
        boundaries=[
            word_boundary("one", 0.0, 200.0),
            word_boundary("two", 200.0, 150.0),
            word_boundary("three", 350.0, 250.0),
        ],
    )
    provider, _ = _provider(session)
    marks: list[WordMark] = []

    [f async for f in provider.synthesize(phrase, on_mark=marks.append)]

    assert [mark.text_of(phrase) for mark in marks] == ["one", "two", "three"]
    assert [mark.offset_ms for mark in marks] == [0.0, 200.0, 350.0]
    assert [mark.index for mark in marks] == [0, 1, 2]


async def test_a_repeated_word_advances_through_the_phrase() -> None:
    phrase = "the cat and the dog"
    session = FakeVoiceStream(
        parts=split(mp3_tone(0.3), 3),
        boundaries=[word_boundary("the", 0.0, 100.0), word_boundary("the", 300.0, 100.0)],
    )
    provider, _ = _provider(session)
    marks: list[WordMark] = []

    [f async for f in provider.synthesize(phrase, on_mark=marks.append)]

    assert [(mark.start, mark.end) for mark in marks] == [(0, 3), (12, 15)]


async def test_a_word_that_is_not_in_the_phrase_is_dropped() -> None:
    """A mark that cannot be placed would highlight the wrong text."""
    session = FakeVoiceStream(
        parts=split(mp3_tone(0.3), 3),
        boundaries=[word_boundary("elsewhere", 0.0, 100.0), word_boundary("two", 100.0, 100.0)],
    )
    provider, _ = _provider(session)
    marks: list[WordMark] = []

    [f async for f in provider.synthesize("one two", on_mark=marks.append)]

    assert [mark.text_of("one two") for mark in marks] == ["two"]


async def test_a_boundary_without_duration_is_dropped() -> None:
    session = FakeVoiceStream(
        parts=split(mp3_tone(0.3), 3), boundaries=[word_boundary("one", 0.0, 0.0)]
    )
    provider, _ = _provider(session)
    marks: list[WordMark] = []

    [f async for f in provider.synthesize("one two", on_mark=marks.append)]

    assert not marks


async def test_synthesis_works_without_anyone_asking_for_marks() -> None:
    provider, _ = _provider()

    frames = [frame async for frame in provider.synthesize("one two")]

    assert frames


# -- tempo -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("speed", "expected"),
    [(1.0, "+0%"), (1.25, "+25%"), (0.5, "-50%")],
)
async def test_speed_becomes_a_percentage_of_the_voice_tempo(
    speed: float, expected: str
) -> None:
    provider, sessions = _provider()

    [frame async for frame in provider.synthesize("hello", speed=speed)]

    assert sessions[0].started == [expected]


async def test_an_impossible_speed_is_refused() -> None:
    provider, _ = _provider()
    with pytest.raises(ValueError, match="speed"):
        [frame async for frame in provider.synthesize("hello", speed=-1.0)]


# -- failures --------------------------------------------------------------


async def test_a_network_failure_becomes_a_provider_failure() -> None:
    """Vendor exceptions must not reach the pipeline unchanged."""
    broken = FakeVoiceStream(parts=split(mp3_tone(0.2), 2), error=OSError("connection reset"))
    provider, _ = _provider(broken)

    with pytest.raises(ProviderError):
        [frame async for frame in provider.synthesize("hello")]


async def test_a_reply_without_audio_is_a_failure() -> None:
    """Silence would look like a spoken phrase and the user would just wait."""
    provider, _ = _provider(FakeVoiceStream(parts=[]))

    with pytest.raises(ProviderError, match="no audio"):
        [frame async for frame in provider.synthesize("hello")]


async def test_unreadable_blocks_do_not_lose_the_phrase() -> None:
    audio = split(mp3_tone(0.5), 6)
    provider, _ = _provider(FakeVoiceStream(parts=[b"\xff\x00garbage", *audio]))

    frames = [frame async for frame in provider.synthesize("hello")]

    assert frames, "a damaged block must cost milliseconds, not the whole prompt"


async def test_a_closed_provider_refuses_work() -> None:
    provider, _ = _provider()
    await provider.aclose()

    with pytest.raises(ProviderUnavailableError):
        [frame async for frame in provider.synthesize("hello")]


async def test_a_missing_package_is_reported_as_unavailable() -> None:
    """Without edge-tts the prompter degrades to text instead of crashing."""
    if importlib.util.find_spec("edge_tts") is not None:
        pytest.skip("edge-tts is installed, so the missing-package path cannot run")
    provider = EdgeTextToSpeechProvider()

    with pytest.raises(ProviderUnavailableError, match="edge-tts"):
        [frame async for frame in provider.synthesize("hello")]
