"""The Silero detector: buffering, hysteresis and the choice between engines."""

from __future__ import annotations

import numpy as np
import pytest

from audio.silero_vad import SileroVoiceActivityDetector
from audio.vad import EnergyVoiceActivityDetector, VoiceActivityDetector, create_detector
from core.models.audio import AudioFrame, SampleFormat

WINDOW = 512


class FakeModel:
    """Stands in for the ONNX model, replaying a scripted probability per window."""

    def __init__(self, probabilities: list[float] | None = None) -> None:
        self._probabilities = list(probabilities or [])
        self.seen: list[int] = []
        self.resets = 0

    def chunk_samples(self) -> int:
        return WINDOW

    def __call__(self, audio: bytes) -> float:
        self.seen.append(len(audio) // 2)
        return self._probabilities.pop(0) if self._probabilities else 0.0

    def reset(self) -> None:
        self.resets += 1


def block(samples: int, *, amplitude: int = 0) -> AudioFrame:
    """A mono int16 block of the requested length."""
    payload = np.full(samples, amplitude, dtype=np.int16)
    return AudioFrame(
        samples=payload.tobytes(),
        sample_rate=16000,
        channels=1,
        sample_format=SampleFormat.INT16,
        timestamp=0.0,
    )


def detector(probabilities: list[float] | None = None) -> tuple[
    SileroVoiceActivityDetector, FakeModel
]:
    model = FakeModel(probabilities)
    return SileroVoiceActivityDetector(model), model


# -- the contract ----------------------------------------------------------


def test_it_satisfies_the_protocol() -> None:
    instance, _ = detector()
    assert isinstance(instance, VoiceActivityDetector)


def test_speech_is_reported_when_the_model_is_sure() -> None:
    instance, _ = detector([0.9])
    assert instance.is_speech(block(WINDOW))


def test_silence_is_not_speech() -> None:
    instance, _ = detector([0.02])
    assert not instance.is_speech(block(WINDOW))


# -- buffering -------------------------------------------------------------


def test_the_model_always_sees_the_window_it_asked_for() -> None:
    """Capture happens to hand over exactly one; the protocol does not promise it."""
    instance, model = detector([0.9, 0.9])

    instance.is_speech(block(WINDOW * 2))

    assert model.seen == [WINDOW, WINDOW]


def test_a_short_block_is_held_until_there_is_a_window() -> None:
    instance, model = detector([0.9])

    first = instance.is_speech(block(WINDOW // 2))
    second = instance.is_speech(block(WINDOW // 2))

    assert not first, "nothing can be decided from half a window"
    assert second
    assert model.seen == [WINDOW]


def test_the_answer_follows_the_most_recent_window() -> None:
    """A block spanning several windows is judged by how it ended."""
    starting, _ = detector([0.01, 0.9])
    ending, _ = detector([0.9, 0.01])

    assert starting.is_speech(block(WINDOW * 2))
    assert not ending.is_speech(block(WINDOW * 2))


def test_a_partial_block_leaves_the_previous_answer_standing() -> None:
    """Deciding on half a window would end a phrase on a ragged block."""
    instance, _ = detector([0.9])

    assert instance.is_speech(block(WINDOW))
    assert instance.is_speech(block(WINDOW // 2))


# -- hysteresis ------------------------------------------------------------


def test_a_dip_inside_a_word_does_not_end_the_phrase() -> None:
    instance, _ = detector([0.9, 0.4])

    assert instance.is_speech(block(WINDOW))
    assert instance.is_speech(block(WINDOW)), "0.4 is below the start but above the stop"


def test_a_quiet_gap_before_speech_is_not_a_phrase() -> None:
    instance, _ = detector([0.4])
    assert not instance.is_speech(block(WINDOW)), "0.4 is not enough to start"


def test_speech_ends_when_the_model_stops_hearing_it() -> None:
    instance, _ = detector([0.9, 0.1])

    instance.is_speech(block(WINDOW))

    assert not instance.is_speech(block(WINDOW))


def test_impossible_thresholds_are_refused() -> None:
    with pytest.raises(ValueError, match="thresholds"):
        SileroVoiceActivityDetector(FakeModel(), start_threshold=0.3, stop_threshold=0.6)


# -- resetting -------------------------------------------------------------


def test_resetting_clears_the_model_and_the_buffer() -> None:
    instance, model = detector([0.9])
    instance.is_speech(block(WINDOW // 2))

    instance.reset()
    instance.is_speech(block(WINDOW // 2))

    assert model.resets == 1
    assert not model.seen, "the half window from before the reset must be gone"


# -- against the real model ------------------------------------------------


def room_noise(seconds: float = 12.0, level: float = 0.00058) -> list[AudioFrame]:
    """The condition that made recognition invent phrases, rebuilt.

    The room measured rms 0.00058 with occasional bursts an order of magnitude
    above it, and those bursts are what the energy detector called speech.
    Rebuilt rather than recorded, so the test does not depend on how quiet the
    machine running it happens to be.
    """
    generator = np.random.default_rng(20260808)
    samples = generator.normal(0.0, level, int(16000 * seconds)).astype(np.float32)
    for start in generator.integers(0, samples.size - 4000, 14):
        samples[int(start) : int(start) + 2000] *= 6.0
    scaled = np.clip(samples * 32767, -32767, 32767).astype(np.int16)
    return [
        AudioFrame(
            samples=scaled[at : at + WINDOW].tobytes(),
            sample_rate=16000,
            channels=1,
            sample_format=SampleFormat.INT16,
            timestamp=0.0,
        )
        for at in range(0, scaled.size - WINDOW, WINDOW)
    ]


def speech_runs(detector: VoiceActivityDetector, frames: list[AudioFrame]) -> list[int]:
    """Lengths, in blocks, of the runs of speech the detector reports."""
    runs: list[int] = []
    current = 0
    for frame in frames:
        if detector.is_speech(frame):
            current += 1
        elif current:
            runs.append(current)
            current = 0
    return runs + ([current] if current else [])


def test_a_quiet_room_is_not_speech() -> None:
    """The defect this detector exists to fix.

    The energy detector reports nine bursts on this signal, one of them long
    enough to reach recognition - which then invented "Продолжение следует..."
    from it, with a no-speech probability of 0.000.
    """
    pytest.importorskip("pysilero_vad")

    assert speech_runs(SileroVoiceActivityDetector(), room_noise()) == []


def test_the_energy_detector_still_fails_this() -> None:
    """Kept so the comparison is not just an assertion in a commit message."""
    runs = speech_runs(EnergyVoiceActivityDetector(), room_noise())
    blocks_per_utterance = 16000 * 0.3 / WINDOW

    assert any(run >= blocks_per_utterance for run in runs), (
        "if this ever stops holding, the energy detector is no longer the weaker one"
    )


# -- choosing an engine ----------------------------------------------------


def test_the_energy_detector_can_be_asked_for_by_name() -> None:
    assert isinstance(create_detector("energy"), EnergyVoiceActivityDetector)


def test_auto_prefers_silero_when_it_is_installed() -> None:
    pytest.importorskip("pysilero_vad")
    assert isinstance(create_detector("auto"), SileroVoiceActivityDetector)


def test_asking_for_silero_by_name_does_not_fall_back_silently() -> None:
    """Falling back would leave the user with the detector they rejected."""
    pytest.importorskip("pysilero_vad")
    assert isinstance(create_detector("silero"), SileroVoiceActivityDetector)
