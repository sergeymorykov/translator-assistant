"""Resampling and chunking of engine PCM into playback frames."""

from __future__ import annotations

import numpy as np
import pytest
from numpy.typing import NDArray

from core.models.audio import AudioFrame, SampleFormat
from services.tts.framing import PcmStream, to_mono_pcm
from tests.fake_tts import PIPER_RATE, tone_pcm

TARGET = 16000
CHUNK_MS = 40.0


def _samples(frames: list[AudioFrame]) -> NDArray[np.int16]:
    joined = b"".join(frame.samples for frame in frames)
    return np.frombuffer(joined, dtype=np.int16)


def _drain(stream: PcmStream, pieces: list[bytes]) -> list[AudioFrame]:
    frames = [frame for piece in pieces for frame in stream.feed(piece)]
    return frames + list(stream.flush())


# -- chunking --------------------------------------------------------------


def test_a_sentence_becomes_many_playback_frames() -> None:
    """Piper hands over a whole sentence; playback must start on a block."""
    stream = PcmStream(source_rate=PIPER_RATE, target_rate=TARGET, chunk_ms=CHUNK_MS)

    frames = _drain(stream, [tone_pcm(PIPER_RATE)])

    assert len(frames) > 20, "a second of speech must not arrive as one block"
    assert all(frame.sample_rate == TARGET for frame in frames)
    assert all(frame.channels == 1 for frame in frames)
    assert all(frame.sample_format is SampleFormat.INT16 for frame in frames)


def test_every_frame_but_the_last_has_the_agreed_size() -> None:
    stream = PcmStream(source_rate=TARGET, target_rate=TARGET, chunk_ms=CHUNK_MS)

    frames = _drain(stream, [tone_pcm(TARGET + 137, rate=TARGET)])

    expected = int(TARGET * CHUNK_MS / 1000)
    assert all(frame.frame_count == expected for frame in frames[:-1])
    assert 0 < frames[-1].frame_count <= expected


def test_timestamps_follow_the_audio() -> None:
    stream = PcmStream(source_rate=TARGET, target_rate=TARGET, chunk_ms=CHUNK_MS)

    frames = _drain(stream, [tone_pcm(TARGET, rate=TARGET)])

    elapsed = 0.0
    for frame in frames:
        assert frame.timestamp == pytest.approx(elapsed)
        elapsed += frame.duration_ms / 1000


# -- resampling ------------------------------------------------------------


def test_the_duration_survives_resampling() -> None:
    stream = PcmStream(source_rate=PIPER_RATE, target_rate=TARGET, chunk_ms=CHUNK_MS)

    frames = _drain(stream, [tone_pcm(PIPER_RATE)])

    assert sum(frame.duration_ms for frame in frames) == pytest.approx(1000.0, abs=1.0)


def test_splitting_the_input_changes_nothing() -> None:
    """The resampler keeps its position, so block boundaries leave no click."""
    whole = tone_pcm(PIPER_RATE // 2)
    at_once = _drain(PcmStream(source_rate=PIPER_RATE, target_rate=TARGET), [whole])
    in_pieces = _drain(
        PcmStream(source_rate=PIPER_RATE, target_rate=TARGET),
        [whole[i : i + 1024] for i in range(0, len(whole), 1024)],
    )

    assert np.array_equal(_samples(at_once), _samples(in_pieces))


def test_equal_rates_pass_the_signal_through_unchanged() -> None:
    pcm = tone_pcm(4096, rate=TARGET)
    stream = PcmStream(source_rate=TARGET, target_rate=TARGET)

    frames = _drain(stream, [pcm])

    assert np.array_equal(_samples(frames), np.frombuffer(pcm, dtype=np.int16))


def test_nothing_is_produced_for_no_audio() -> None:
    stream = PcmStream(source_rate=PIPER_RATE, target_rate=TARGET)
    assert _drain(stream, [b""]) == []


# -- guards ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("source_rate", "target_rate", "chunk_ms"),
    [(0, TARGET, CHUNK_MS), (PIPER_RATE, 0, CHUNK_MS), (PIPER_RATE, TARGET, 0.0)],
)
def test_impossible_settings_are_refused(
    source_rate: int, target_rate: int, chunk_ms: float
) -> None:
    with pytest.raises(ValueError):
        PcmStream(source_rate=source_rate, target_rate=target_rate, chunk_ms=chunk_ms)


def test_channels_are_averaged_down_to_one() -> None:
    """The monitor output is opened with a fixed channel count."""
    stereo = np.array([[100, 300], [-100, -300]], dtype=np.int16).tobytes()

    mono = np.frombuffer(to_mono_pcm(stereo, channels=2), dtype=np.int16)

    assert list(mono) == [200, -200]


def test_mono_is_left_alone() -> None:
    pcm = tone_pcm(64)
    assert to_mono_pcm(pcm, channels=1) is pcm
