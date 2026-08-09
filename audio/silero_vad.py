"""Voice activity detection with Silero.

The energy detector it replaces cannot do this job. Measured on this machine, a
quiet room made it report fourteen bursts of "speech" in twelve seconds, which
the segmenter glued into utterances long enough to reach recognition - and
recognition then invented "Продолжение следует..." from them, confidently
(``no_speech_prob`` 0.000). No threshold saves it: those bursts sat 5-80x above
the noise floor, and so does real speech.

Silero is a small neural model that decides what speech sounds like rather than
how loud it is. On the same twelve seconds of that room it never once exceeded a
probability of 0.03. It costs 0.11 ms per 32 ms block, so it is free at this
scale, and it runs on the ONNX runtime that speech recognition already pulls in.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
from numpy.typing import NDArray

from audio.conversion import to_mono_samples
from config import settings
from core.models.audio import AudioFrame

logger = logging.getLogger(__name__)

_INT16_SCALE = 32767.0


class SileroVoiceActivityDetector:
    """Reports speech using Silero's own judgement of what speech is.

    Two thresholds rather than one, for the same reason the energy detector had
    them: a dip inside a word must not end the utterance. Starting requires
    clear speech, continuing only requires that it has not clearly stopped.
    """

    __slots__ = ("_active", "_model", "_pending", "_start", "_stop", "_window")

    def __init__(
        self,
        model: Any | None = None,
        *,
        start_threshold: float = settings.VAD_SPEECH_THRESHOLD,
        stop_threshold: float = settings.VAD_CONTINUE_THRESHOLD,
    ) -> None:
        if not 0.0 < stop_threshold <= start_threshold <= 1.0:
            raise ValueError("thresholds must satisfy 0 < stop <= start <= 1")
        self._model = model if model is not None else _load_model()
        self._start = start_threshold
        self._stop = stop_threshold
        self._window = int(self._model.chunk_samples())
        self._pending = np.zeros(0, dtype=np.int16)
        self._active = False

    @property
    def window_samples(self) -> int:
        """How many samples the model judges at a time."""
        return self._window

    def is_speech(self, frame: AudioFrame) -> bool:
        """True when the block sounds like someone talking.

        Blocks are buffered to the size the model wants, so a caller feeding
        anything other than exactly one window still gets an answer; capture
        happens to hand over exactly one.

        The answer is the verdict on the most recent complete window. A block
        too short to fill one decides nothing and leaves the previous answer
        standing, which is what keeps a phrase from ending on a partial block.
        """
        self._pending = np.concatenate((self._pending, _as_int16(frame)))
        while self._pending.size >= self._window:
            chunk, self._pending = self._pending[: self._window], self._pending[self._window :]
            probability = float(self._model(chunk.tobytes()))
            threshold = self._stop if self._active else self._start
            self._active = probability >= threshold
        return self._active

    def reset(self) -> None:
        """Forget the model's memory of the stream and the buffered tail."""
        self._model.reset()
        self._pending = np.zeros(0, dtype=np.int16)
        self._active = False


def _as_int16(frame: AudioFrame) -> NDArray[np.int16]:
    """The block as mono 16-bit samples at the rate the model expects."""
    mono = to_mono_samples(frame, sample_rate=settings.AUDIO_SAMPLE_RATE)
    scaled: NDArray[np.int16] = np.clip(
        mono * _INT16_SCALE, -_INT16_SCALE, _INT16_SCALE
    ).astype(np.int16)
    return scaled


def _load_model() -> Any:
    """The bundled ONNX model. Raises when the package is not installed."""
    from pysilero_vad import SileroVoiceActivityDetector as _Model

    logger.info("Loading the Silero voice activity model")
    return _Model()
