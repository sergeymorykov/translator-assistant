"""Voice activity detection.

The detector is adaptive because measurements on real hardware showed the same
signal arriving at wildly different levels depending on system volume, so these
tests check behaviour relative to the noise floor, not against fixed numbers.
"""

from __future__ import annotations

import pytest

from audio.vad import EnergyVoiceActivityDetector, VoiceActivityDetector
from tests.fake_audio import silence, tone


def settled(detector: EnergyVoiceActivityDetector, level: int, blocks: int = 40) -> None:
    """Let the detector learn a background level."""
    block = silence(160) if level == 0 else tone(160, amplitude=level)
    for _ in range(blocks):
        detector.is_speech(block)


def test_satisfies_the_protocol() -> None:
    assert isinstance(EnergyVoiceActivityDetector(), VoiceActivityDetector)


def test_silence_is_not_speech() -> None:
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=0)
    assert not detector.is_speech(silence(160))


def test_a_loud_block_is_speech() -> None:
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=0)
    assert detector.is_speech(tone(160))


def test_speech_is_detected_over_a_noisy_background() -> None:
    """A quiet room and a noisy one must both work."""
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=400)
    assert not detector.is_speech(tone(160, amplitude=400))
    assert detector.is_speech(tone(160, amplitude=12000))


def test_the_same_level_can_be_noise_or_speech_depending_on_the_floor() -> None:
    """This is the whole point of adapting instead of using a fixed threshold."""
    quiet = EnergyVoiceActivityDetector()
    settled(quiet, level=100)
    loud = EnergyVoiceActivityDetector()
    settled(loud, level=6000)

    probe = 2000
    assert quiet.is_speech(tone(160, amplitude=probe))
    assert not loud.is_speech(tone(160, amplitude=probe))


def test_hysteresis_keeps_a_quiet_moment_inside_speech() -> None:
    """A dip inside a word must not cut the utterance in half."""
    detector = EnergyVoiceActivityDetector(start_factor=3.0, stop_factor=1.6)
    settled(detector, level=300)
    assert detector.is_speech(tone(160, amplitude=9000))
    assert detector.is_speech(tone(160, amplitude=1200)), "a dip must not end speech at once"


def test_noise_floor_follows_a_rising_background() -> None:
    """A level that stays just under the threshold is background, and is learnt."""
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=100)
    quiet_floor = detector.noise_floor
    settled(detector, level=200)
    assert detector.noise_floor > quiet_floor


def test_noise_floor_is_frozen_during_speech() -> None:
    """Otherwise a long sentence would teach the detector to ignore itself."""
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=200)
    floor = detector.noise_floor

    for _ in range(20):
        assert detector.is_speech(tone(160, amplitude=15000))

    assert detector.noise_floor == pytest.approx(floor)


def test_endless_speech_is_treated_as_a_noisy_room() -> None:
    """A steady noise must not be reported as one utterance that never ends."""
    detector = EnergyVoiceActivityDetector(calibration_blocks=5, max_speech_blocks=10)
    settled(detector, level=100, blocks=5)

    reported = [detector.is_speech(tone(160, amplitude=9000)) for _ in range(12)]
    assert reported[0] is True
    assert reported[-1] is False, "the detector must give up and re-calibrate"
    assert detector.is_calibrating


def test_nothing_is_reported_while_calibrating() -> None:
    """The first blocks describe the room, not what was said."""
    detector = EnergyVoiceActivityDetector(calibration_blocks=5)
    assert detector.is_calibrating
    for _ in range(5):
        assert not detector.is_speech(tone(160, amplitude=15000))
    assert not detector.is_calibrating


def test_reset_forgets_everything_and_recalibrates() -> None:
    detector = EnergyVoiceActivityDetector()
    settled(detector, level=5000)
    detector.reset()

    assert detector.noise_floor < 0.01
    assert detector.is_calibrating
    settled(detector, level=0)
    assert detector.is_speech(tone(160))


def test_invalid_factors_are_rejected() -> None:
    with pytest.raises(ValueError, match="start_factor"):
        EnergyVoiceActivityDetector(start_factor=1.0, stop_factor=2.0)


def test_invalid_rates_are_rejected() -> None:
    with pytest.raises(ValueError, match="fall_rate"):
        EnergyVoiceActivityDetector(fall_rate=0.0)
    with pytest.raises(ValueError, match="rise_rate"):
        EnergyVoiceActivityDetector(rise_rate=1.0)
