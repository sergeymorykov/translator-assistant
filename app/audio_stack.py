"""Assembly of the audio layer.

Kept apart from :mod:`app.composition` so that the application can be built
without audio at all - which is what the tests and the typed input mode do.

Nothing here is fatal: if a device cannot be opened the pipeline it feeds goes
quiet, and everything else keeps running.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from audio.backend import AudioBackend
from audio.capture import AudioCapture
from audio.devices import DeviceRegistry
from audio.playback import PrompterPlayback
from audio.playback_gate import PlaybackGate
from audio.segmenter import UtteranceSegmenter
from audio.vad import EnergyVoiceActivityDetector
from core.event_bus import EventBus
from core.events.base import PipelineId
from core.models.enums import AudioDeviceRole

logger = logging.getLogger(__name__)


@dataclass
class AudioStack:
    """Devices, capture threads, segmenters and prompter playback."""

    bus: EventBus
    backend: AudioBackend
    registry: DeviceRegistry = field(init=False)
    captures: dict[PipelineId, AudioCapture] = field(init=False)
    segmenters: dict[PipelineId, UtteranceSegmenter] = field(init=False)
    playback: PrompterPlayback = field(init=False)
    gate: PlaybackGate = field(init=False)

    def __post_init__(self) -> None:
        self.registry = DeviceRegistry(self.bus, self.backend)
        self.gate = PlaybackGate(self.bus)
        self.captures = {
            pipeline: AudioCapture(self.bus, pipeline, self.backend) for pipeline in PipelineId
        }
        self.segmenters = {
            pipeline: UtteranceSegmenter(
                self.bus,
                pipeline,
                EnergyVoiceActivityDetector(),
                # Only the inbound side can hear the prompter: it captures the
                # very device the prompter plays into.
                gate=self.gate if pipeline is PipelineId.INBOUND else None,
            )
            for pipeline in PipelineId
        }
        self.playback = PrompterPlayback(self.bus, self.backend)

    def start(self) -> bool:
        """Open every device that is available. False when audio is unusable."""
        if not self.registry.start():
            logger.warning("Running without audio; typed input still works")
            return False
        self.gate.start()
        for segmenter in self.segmenters.values():
            segmenter.start()
        self._warn_if_prompter_is_audible_to_itself()
        started = [self._start_capture(pipeline) for pipeline in PipelineId]
        started.append(self._start_playback())
        return any(started)

    def stop(self) -> None:
        """Close every device and stop every thread."""
        self.playback.stop()
        for capture in self.captures.values():
            capture.stop()
        for segmenter in self.segmenters.values():
            segmenter.stop()
        self.gate.stop()
        self.registry.stop()

    def _warn_if_prompter_is_audible_to_itself(self) -> None:
        """Say plainly when the prompter will be captured by its own loopback."""
        loopback = self.registry.selected(AudioDeviceRole.SYSTEM_LOOPBACK)
        output = self.registry.selected(AudioDeviceRole.MONITOR_OUTPUT)
        if loopback is not None and output is not None and loopback.name == output.name:
            logger.info(
                "The prompter plays into %r, which is also the captured device; "
                "the inbound pipeline is muted while it speaks",
                output.name,
            )

    def _start_capture(self, pipeline: PipelineId) -> bool:
        device = self.registry.selected(pipeline.capture_role)
        if device is None:
            logger.warning("No device for %s; that pipeline stays silent", pipeline.value)
            return False
        return self.captures[pipeline].start(device)

    def _start_playback(self) -> bool:
        device = self.registry.selected(AudioDeviceRole.MONITOR_OUTPUT)
        if device is None:
            logger.warning("No headphones found; the prompter stays silent")
            return False
        return self.playback.start(device)
