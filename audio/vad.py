"""Voice activity detection.

Behind a protocol, so the detector can be replaced by WebRTC or Silero later
without touching the pipeline.

The bundled detector is adaptive rather than fixed threshold: measurements on
real hardware showed the same signal arriving twenty times quieter or louder
depending on system volume and microphone gain, so an absolute level cannot
decide what counts as speech. It tracks the noise floor instead and reacts to
how far above it the signal is.
"""

from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

from audio.conversion import rms
from config import settings
from core.models.audio import AudioFrame

logger = logging.getLogger(__name__)


@runtime_checkable
class VoiceActivityDetector(Protocol):
    """Decides whether a block of audio contains speech."""

    def is_speech(self, frame: AudioFrame) -> bool:
        """True when the block sounds like someone talking."""
        ...

    def reset(self) -> None:
        """Forget the accumulated state, e.g. after switching device."""
        ...


def create_detector(engine: str = settings.VAD_ENGINE) -> VoiceActivityDetector:
    """The detector to listen with.

    Silero when it is available, because loudness alone cannot tell a quiet
    room from a person and the energy detector below lets a microphone's own
    hiss through as speech. The energy detector remains the fallback: without a
    detector at all there is no pipeline, and a poor one still beats none.
    """
    if engine == "energy":
        return EnergyVoiceActivityDetector()
    try:
        from audio.silero_vad import SileroVoiceActivityDetector

        return SileroVoiceActivityDetector()
    except Exception as error:
        if engine != "auto":
            raise
        logger.warning(
            "Silero is unavailable (%s); falling back to the energy detector, which "
            'reports quiet rooms as speech. Install it with pip install -e ".[vad]"',
            error,
        )
        return EnergyVoiceActivityDetector()


class EnergyVoiceActivityDetector:
    """Loudness relative to a running estimate of the noise floor.

    Three things make it survive real rooms:

    * a short calibration at the start, so the first estimate comes from the
      room rather than from a guess;
    * asymmetric tracking - the floor drops quickly, rises slowly and never
      moves while speech is being reported, so a long sentence cannot teach the
      detector to ignore itself; a steady noise that never stops instead
      triggers a re-calibration, so a fan switching on is eventually accepted
      as background;
    * two thresholds - speech must clearly exceed the floor to start but only
      fall near it to stop, so a dip inside a word does not cut an utterance in
      half.
    """

    __slots__ = (
        "_active",
        "_calibration_blocks",
        "_calibration_left",
        "_fall_rate",
        "_floor",
        "_max_speech_blocks",
        "_minimum",
        "_rise_rate",
        "_speech_blocks",
        "_start_factor",
        "_stop_factor",
    )

    def __init__(
        self,
        *,
        start_factor: float = 3.0,
        stop_factor: float = 1.6,
        fall_rate: float = 0.3,
        rise_rate: float = 0.05,
        minimum_level: float = 0.0005,
        calibration_blocks: int = 15,
        max_speech_blocks: int = 600,
    ) -> None:
        if start_factor <= stop_factor:
            raise ValueError("start_factor must exceed stop_factor")
        for name, rate in (("fall_rate", fall_rate), ("rise_rate", rise_rate)):
            if not 0.0 < rate < 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        if max_speech_blocks <= 0:
            raise ValueError("max_speech_blocks must be positive")
        self._start_factor = start_factor
        self._stop_factor = stop_factor
        self._fall_rate = fall_rate
        self._rise_rate = rise_rate
        self._minimum = minimum_level
        self._floor = minimum_level
        self._active = False
        self._calibration_blocks = calibration_blocks
        self._calibration_left = calibration_blocks
        self._max_speech_blocks = max_speech_blocks
        self._speech_blocks = 0

    @property
    def noise_floor(self) -> float:
        """Current estimate of background loudness."""
        return self._floor

    @property
    def is_calibrating(self) -> bool:
        """True while the first blocks are still being used to learn the room."""
        return self._calibration_left > 0

    def is_speech(self, frame: AudioFrame) -> bool:
        """Update the noise estimate and report whether speech is present."""
        level = rms(frame)
        if self._calibration_left > 0:
            self._calibrate(level)
            return False
        factor = self._stop_factor if self._active else self._start_factor
        self._active = level > max(self._floor * factor, self._minimum)
        if self._active and self._stuck():
            return False
        self._track(level)
        return self._active

    def reset(self) -> None:
        """Forget the noise estimate, the decision and the calibration."""
        self._floor = self._minimum
        self._active = False
        self._speech_blocks = 0
        self._calibration_left = max(self._calibration_blocks, 1)

    def _stuck(self) -> bool:
        """Speech that never ends is not speech, it is a noisy room.

        Without this the detector would report one endless utterance, because
        the floor deliberately does not follow the signal while speech is on.
        """
        self._speech_blocks += 1
        if self._speech_blocks < self._max_speech_blocks:
            return False
        self.reset()
        return True

    def _calibrate(self, level: float) -> None:
        """Learn the room quickly, and report nothing while doing it."""
        self._calibration_left -= 1
        self._floor += (level - self._floor) * 0.5
        self._floor = max(self._floor, self._minimum * 0.1)

    def _track(self, level: float) -> None:
        """Fast downwards, slow upwards, frozen while speech is reported."""
        if self._active:
            return
        self._speech_blocks = 0
        rate = self._fall_rate if level < self._floor else self._rise_rate
        self._floor += (level - self._floor) * rate
        self._floor = max(self._floor, self._minimum * 0.1)
