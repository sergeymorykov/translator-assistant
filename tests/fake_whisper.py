"""A stand-in for faster-whisper.

The engine's accuracy was measured separately on real speech; these fakes exist
to test the plumbing around it - streaming, confidence, threading and failures.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.models.audio import AudioFrame
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError
from services.stt import WhisperModelPool
from services.stt.model_pool import ModelSpec
from tests.fake_audio import RATE, tone


@dataclass
class FakeSegment:
    """What faster-whisper yields for one piece of an utterance."""

    text: str
    avg_logprob: float = -0.2
    no_speech_prob: float = 0.01


class FakeModel:
    """Stands in for WhisperModel."""

    def __init__(self, segments: list[FakeSegment], *, fail: bool = False) -> None:
        self._segments = segments
        self._fail = fail
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Any, Any]:
        if self._fail:
            raise RuntimeError("model exploded")
        self.calls.append({"frames": len(audio), **kwargs})
        return iter(self._segments), None


class FakePool(WhisperModelPool):
    """A pool that hands out a fake model instead of loading one."""

    def __init__(self, model: FakeModel | None = None, *, error: str | None = None) -> None:
        super().__init__(ModelSpec(size="tiny", device="cpu", compute_type="int8"))
        self._fake = model or FakeModel([FakeSegment("hello there")])
        self._error = error

    def acquire(self) -> Any:
        if self._error is not None:
            raise ProviderUnavailableError(ServiceKind.STT, self._error)
        return self._fake


def speech_frame(seconds: float = 1.0) -> AudioFrame:
    """A frame long enough to look like an utterance."""
    return tone(int(RATE * seconds))
