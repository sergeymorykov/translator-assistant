"""Stand-ins for the two voice engines.

The voices themselves are not under test - their quality is a listening
judgement, not an assertion. What these fakes exercise is the plumbing around
them: streaming, resampling, chunking, tempo and failure handling.
"""

from __future__ import annotations

import math
import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError
from services.tts.voice_pool import PiperVoicePool, VoiceSpec

PIPER_RATE = 22050
"""What a "medium" Piper voice actually speaks at."""


def tone_pcm(frames: int, *, rate: int = PIPER_RATE, hz: float = 220.0) -> bytes:
    """A sine wave as int16 mono, the shape an engine hands over."""
    step = 2 * math.pi * hz / rate
    return struct.pack(f"<{frames}h", *(int(8000 * math.sin(step * i)) for i in range(frames)))


@dataclass
class FakeAudioChunk:
    """What Piper yields for one sentence."""

    audio_int16_bytes: bytes
    sample_rate: int = PIPER_RATE
    sample_channels: int = 1


class FakeVoice:
    """Stands in for PiperVoice."""

    def __init__(self, chunks: list[FakeAudioChunk] | None = None, *, fail: bool = False) -> None:
        self._chunks = chunks if chunks is not None else [FakeAudioChunk(tone_pcm(PIPER_RATE))]
        self._fail = fail
        self.calls: list[dict[str, Any]] = []

    def synthesize(self, text: str, syn_config: Any = None) -> list[FakeAudioChunk]:
        if self._fail:
            raise RuntimeError("voice exploded")
        self.calls.append({"text": text, "syn_config": syn_config})
        return list(self._chunks)


@dataclass(frozen=True, slots=True)
class FakeSynthesisConfig:
    """Piper's per-request settings; only the tempo matters here."""

    length_scale: float


class FakePool(PiperVoicePool):
    """A pool that hands out a fake voice instead of downloading one."""

    def __init__(self, voice: FakeVoice | None = None, *, error: str | None = None) -> None:
        super().__init__(VoiceSpec(name="test-voice"))
        self._fake = voice or FakeVoice()
        self._error = error

    def acquire(self) -> Any:
        if self._error is not None:
            raise ProviderUnavailableError(ServiceKind.TTS, self._error)
        return self._fake

    def synthesis_config(self, speed: float) -> Any:
        return FakeSynthesisConfig(length_scale=1.0 / speed)


@dataclass
class FakeVoiceStream:
    """Stands in for edge-tts Communicate, replaying prepared MP3 pieces."""

    parts: list[bytes]
    rate: str = "+0%"
    error: Exception | None = None
    started: list[str] = field(default_factory=list)

    boundaries: list[dict[str, Any]] = field(default_factory=list)
    """Word timings the service interleaves with the audio, in 100 ns ticks."""

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        self.started.append(self.rate)
        for boundary in self.boundaries or [{"offset": 0, "duration": 0, "text": "word"}]:
            yield {"type": "WordBoundary", **boundary}
        for part in self.parts:
            yield {"type": "audio", "data": part}
        if self.error is not None:
            raise self.error


def word_boundary(text: str, offset_ms: float, duration_ms: float) -> dict[str, Any]:
    """One timing in the units the service actually reports."""
    return {
        "text": text,
        "offset": int(offset_ms * 10_000),
        "duration": int(duration_ms * 10_000),
    }
