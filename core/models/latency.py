"""Latency models.

The two second budget from ARCHITECTURE.md is only enforceable if every stage is
measured, so the stages are part of the domain model rather than log strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum, unique
from uuid import UUID

from core.models.enums import PipelineId


@unique
class PipelineStage(StrEnum):
    """Stages a single utterance passes through."""

    AUDIO_CAPTURE = "audio_capture"
    VAD = "vad"
    STT = "stt"
    TRANSLATION = "translation"
    TTS = "tts"
    PLAYBACK = "playback"
    END_TO_END = "end_to_end"


@dataclass(frozen=True, slots=True, kw_only=True)
class LatencySample:
    """Duration of one stage for one utterance."""

    correlation_id: UUID
    pipeline: PipelineId
    stage: PipelineStage
    elapsed_ms: float
