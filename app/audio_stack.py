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
from audio.vad import create_detector
from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import AudioDeviceSelected
from core.events.base import PipelineId
from core.events.ui import MicrophoneMuteToggled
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
    subscriptions: list[Subscription] = field(init=False, default_factory=list)
    listening_to_microphone: bool = settings.MICROPHONE_ENABLED_BY_DEFAULT
    """Whether the user's own voice is an input at all. Off by default."""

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
                # One detector per pipeline: each keeps state about its own
                # stream, and the two hear entirely different things.
                create_detector(),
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
        started = [
            self._start_capture(pipeline)
            for pipeline in PipelineId
            if pipeline is not PipelineId.OUTBOUND or self.listening_to_microphone
        ]
        started.append(self._start_playback())
        self._follow_selection()
        return any(started)

    def stop(self) -> None:
        """Close every device and stop every thread."""
        for subscription in self.subscriptions:
            self.bus.unsubscribe(subscription)
        self.subscriptions.clear()
        self.playback.stop()
        for capture in self.captures.values():
            capture.stop()
        for segmenter in self.segmenters.values():
            segmenter.stop()
        self.gate.stop()
        self.registry.stop()

    def _follow_selection(self) -> None:
        """Act on what the user picks, rather than only remembering it."""
        if self.subscriptions:
            return
        keep = OverflowPolicy.UNBOUNDED
        self.subscriptions = [
            self.bus.subscribe(AudioDeviceSelected, self._on_selected, policy=keep),
            self.bus.subscribe(MicrophoneMuteToggled, self._on_microphone, policy=keep),
        ]

    async def _on_microphone(self, event: MicrophoneMuteToggled) -> None:
        """Open or close the microphone, which is the user's own voice.

        Muted is the resting state: with it open the application hears the user
        reading a suggestion out loud and starts translating them back to
        themselves.
        """
        self.listening_to_microphone = not event.muted
        if self.listening_to_microphone:
            self._start_capture(PipelineId.OUTBOUND)
            return
        self.captures[PipelineId.OUTBOUND].stop()
        self.segmenters[PipelineId.OUTBOUND].stop()
        self.segmenters[PipelineId.OUTBOUND].start()
        logger.info("The microphone is muted; only the meeting is listened to")

    async def _on_selected(self, event: AudioDeviceSelected) -> None:
        """Reopen the stream a role uses, so choosing a device takes effect.

        Without this the registry remembers the choice and the audio keeps
        coming from whatever was opened at start-up - which on this machine
        meant the room speakers, so the prompter was heard by the microphone
        and the outbound pipeline translated the application's own voice.
        """
        if event.role is AudioDeviceRole.MONITOR_OUTPUT:
            if self.playback.device != event.device:
                self.playback.stop()
                self._start_playback()
            return
        for pipeline in PipelineId:
            if pipeline.capture_role is event.role:
                self._reopen_capture(pipeline, event)

    def _reopen_capture(self, pipeline: PipelineId, event: AudioDeviceSelected) -> None:
        """Point one pipeline at a different device, forgetting the old stream."""
        if self.captures[pipeline].device == event.device:
            return
        if pipeline is PipelineId.OUTBOUND and not self.listening_to_microphone:
            # Picking which microphone to use must not start listening to it.
            return
        logger.info("Switching %s to %r", pipeline.value, event.device.name)
        self.captures[pipeline].stop()
        # The detector has learned the old device; the segmenter drops that.
        self.segmenters[pipeline].stop()
        self.segmenters[pipeline].start()
        self._start_capture(pipeline)
        self._warn_if_prompter_is_audible_to_itself()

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
