"""Audio capture.

The backend blocks, so each device is read by its own thread and blocks reach
the loop through ``publish_threadsafe``. This is what keeps the requirement
"audio processing never blocks UI" true at the point where audio enters.

One capture serves one pipeline: the microphone feeds OUTBOUND, the system
loopback feeds INBOUND.
"""

from __future__ import annotations

import logging
import threading

from audio.backend import AudioBackend, AudioBackendError, CaptureStream
from config import settings
from core.event_bus import EventBus
from core.events.audio import AudioCaptureStarted, AudioCaptureStopped, AudioChunkCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.logging_setup import log_context
from core.models.audio import AudioDeviceInfo
from core.models.health import ServiceHealth, ServiceKind

logger = logging.getLogger(__name__)

_BLOCK_MS = 32.0
"""Block length. Short enough for responsive detection, long enough to be cheap."""


class AudioCapture:
    """Reads one device in a thread and publishes what it hears."""

    def __init__(
        self,
        bus: EventBus,
        pipeline: PipelineId,
        backend: AudioBackend,
        *,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        channels: int = settings.AUDIO_CHANNELS,
        block_ms: float = _BLOCK_MS,
    ) -> None:
        self._bus = bus
        self._pipeline = pipeline
        self._backend = backend
        self._sample_rate = sample_rate
        self._channels = channels
        self._block_frames = max(1, int(sample_rate * block_ms / 1000))
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._device: AudioDeviceInfo | None = None

    @property
    def is_running(self) -> bool:
        """Whether the capture thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def device(self) -> AudioDeviceInfo | None:
        """The device currently being read."""
        return self._device

    def start(self, device: AudioDeviceInfo) -> bool:
        """Begin capturing. Returns False when the device could not be opened."""
        if device.role is not self._pipeline.capture_role:
            raise ValueError(f"{device.role.value} cannot feed the {self._pipeline.value} pipeline")
        self.stop()
        try:
            stream = self._backend.open_capture(
                device,
                sample_rate=self._sample_rate,
                channels=self._channels,
                block_frames=self._block_frames,
            )
        except AudioBackendError as error:
            self._report_failure(error)
            return False

        self._device = device
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(stream,), name=f"capture:{self._pipeline.value}", daemon=True
        )
        self._thread.start()
        logger.info("Capturing %r for %s", device.name, self._pipeline.value)
        self._bus.publish(
            AudioCaptureStarted(pipeline=self._pipeline, role=device.role)
        )
        return True

    def stop(self) -> None:
        """Stop capturing and wait for the thread to finish."""
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        thread.join(timeout=2.0)
        self._thread = None
        if self._device is not None:
            self._bus.publish(
                AudioCaptureStopped(pipeline=self._pipeline, role=self._device.role)
            )
        self._device = None

    def _run(self, stream: CaptureStream) -> None:
        """Read blocks until asked to stop. Runs outside the event loop."""
        try:
            while not self._stop.is_set():
                frame = stream.read(self._block_frames)
                if frame.is_empty:
                    continue
                self._bus.publish_threadsafe(
                    AudioChunkCaptured(pipeline=self._pipeline, frame=frame)
                )
        except AudioBackendError as error:
            self._report_failure_threadsafe(error)
        except Exception as error:
            logger.exception("Capture thread for %s failed", self._pipeline.value)
            self._report_failure_threadsafe(AudioBackendError(str(error)))
        finally:
            stream.close()

    def _report_failure(self, error: AudioBackendError) -> None:
        """A dead capture degrades its pipeline; the other one keeps working."""
        logger.warning(
            "Capture unavailable for %s: %s",
            self._pipeline.value,
            error,
            extra=log_context(pipeline=self._pipeline, correlation_id=None),
        )
        correlation_id = new_correlation_id()
        self._bus.publish(
            ServiceHealthChanged(
                correlation_id=correlation_id,
                pipeline=self._pipeline,
                service=ServiceKind.CAPTURE,
                health=ServiceHealth.UNAVAILABLE,
                detail=str(error),
            )
        )
        self._bus.publish(
            ErrorOccurred(
                correlation_id=correlation_id,
                pipeline=self._pipeline,
                source="audio capture",
                message=str(error),
                recoverable=True,
            )
        )

    def _report_failure_threadsafe(self, error: AudioBackendError) -> None:
        """Same report, from the capture thread."""
        correlation_id = new_correlation_id()
        self._bus.publish_threadsafe(
            ServiceHealthChanged(
                correlation_id=correlation_id,
                pipeline=self._pipeline,
                service=ServiceKind.CAPTURE,
                health=ServiceHealth.UNAVAILABLE,
                detail=str(error),
            )
        )
        self._bus.publish_threadsafe(
            ErrorOccurred(
                correlation_id=correlation_id,
                pipeline=self._pipeline,
                source="audio capture",
                message=str(error),
                recoverable=True,
            )
        )
