"""Prompter playback into the user's headphones.

Subscribes to the synthesized chunks and writes them to the monitor output -
the only device the prompter is ever allowed to reach.

Writing blocks, so it happens on its own thread. A queue in front of it means
synthesis never waits for the sound card, and it can be emptied instantly when
the remote participant starts speaking.
"""

from __future__ import annotations

import logging
import queue
import threading

from audio.backend import AudioBackend, AudioBackendError, PlaybackStream
from config import settings
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.base import PipelineId
from core.events.prompter import PlaybackCancelled, SpeechAudioChunkReady, StopPlaybackRequested
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.models.audio import AudioDeviceInfo, AudioFrame
from core.models.enums import PlaybackStopReason
from core.models.health import ServiceHealth, ServiceKind

logger = logging.getLogger(__name__)

_QUEUE_SECONDS = 60.0
"""How much unplayed audio the queue may hold.

Sized by time rather than by blocks. A local voice hands over a whole phrase at
once, so the queue has to hold all of it: at 256 blocks of 40 ms it held ten
seconds, and a suggested answer of thirteen seconds lost its tail - dozens of
blocks dropped, and the phrase came out truncated. A minute of audio is a
megabyte and a half, which is nothing, and no phrase is that long.
"""

_QUEUE_LIMIT = int(_QUEUE_SECONDS * 1000 / settings.TTS_CHUNK_MS)


class PrompterPlayback:
    """Plays the prompter audio, and stops the moment it is told to."""

    def __init__(
        self,
        bus: EventBus,
        backend: AudioBackend,
        *,
        sample_rate: int = settings.AUDIO_SAMPLE_RATE,
        channels: int = settings.AUDIO_CHANNELS,
    ) -> None:
        self._bus = bus
        self._backend = backend
        self._sample_rate = sample_rate
        self._channels = channels
        self._queue: queue.Queue[AudioFrame | None] = queue.Queue(maxsize=_QUEUE_LIMIT)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._device: AudioDeviceInfo | None = None
        self._subscriptions: list[Subscription] = []

    @property
    def is_running(self) -> bool:
        """Whether the playback thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def device(self) -> AudioDeviceInfo | None:
        """The headphones currently in use."""
        return self._device

    # -- lifecycle ---------------------------------------------------------

    def start(self, device: AudioDeviceInfo) -> bool:
        """Open the headphones and begin serving chunks."""
        self.stop()
        try:
            stream = self._backend.open_playback(
                device,
                sample_rate=self._sample_rate,
                channels=self._channels,
                block_frames=0,
            )
        except AudioBackendError as error:
            self._report_failure(error)
            return False

        self._device = device
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(stream,), name="playback:prompter", daemon=True
        )
        self._thread.start()
        self._subscribe()
        logger.info("Prompter will be heard in %r", device.name)
        return True

    def stop(self) -> None:
        """Stop playing and release the device."""
        self._unsubscribe()
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        self.discard()
        self._queue.put(None)
        thread.join(timeout=2.0)
        self._thread = None
        self._device = None

    def _subscribe(self) -> None:
        if self._subscriptions:
            return
        self._subscriptions = [
            self._bus.subscribe(
                SpeechAudioChunkReady,
                self._on_chunk,
                pipeline=PipelineId.OUTBOUND,
                policy=OverflowPolicy.UNBOUNDED,
            ),
            self._bus.subscribe(
                StopPlaybackRequested,
                self._on_stop,
                policy=OverflowPolicy.UNBOUNDED,
            ),
            self._bus.subscribe(
                PlaybackCancelled,
                self._on_cancelled,
                policy=OverflowPolicy.UNBOUNDED,
            ),
        ]

    def _unsubscribe(self) -> None:
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()

    # -- queue -------------------------------------------------------------

    def discard(self) -> int:
        """Drop everything not yet played. Returns how many blocks were lost."""
        dropped = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return dropped
            self._queue.task_done()
            if item is not None:
                dropped += 1

    async def _on_chunk(self, event: SpeechAudioChunkReady) -> None:
        try:
            self._queue.put_nowait(event.frame)
        except queue.Full:
            logger.warning("Playback queue is full, dropping a chunk")

    async def _on_stop(self, event: StopPlaybackRequested) -> None:
        """Barge-in must be audible immediately, so the queue is emptied now."""
        dropped = self.discard()
        if dropped:
            logger.info(
                "Playback interrupted (%s), dropped %d block(s)", event.reason.value, dropped
            )

    async def _on_cancelled(self, event: PlaybackCancelled) -> None:
        self.discard()

    # -- thread ------------------------------------------------------------

    def _run(self, stream: PlaybackStream) -> None:
        """Write queued blocks until asked to stop. Runs outside the event loop."""
        try:
            while not self._stop.is_set():
                frame = self._queue.get()
                self._queue.task_done()
                if frame is None:
                    break
                stream.write(frame)
        except AudioBackendError as error:
            self._report_failure_threadsafe(error)
        except Exception as error:
            logger.exception("Playback thread failed")
            self._report_failure_threadsafe(AudioBackendError(str(error)))
        finally:
            stream.close()

    # -- degradation -------------------------------------------------------

    def _report_failure(self, error: AudioBackendError) -> None:
        """Losing playback silences the prompter; the text stays on screen."""
        logger.warning("Prompter playback unavailable: %s", error)
        for event in self._failure_events(error):
            self._bus.publish(event)

    def _report_failure_threadsafe(self, error: AudioBackendError) -> None:
        for event in self._failure_events(error):
            self._bus.publish_threadsafe(event)

    def _failure_events(
        self, error: AudioBackendError
    ) -> tuple[ServiceHealthChanged, PlaybackCancelled, ErrorOccurred]:
        return (
            ServiceHealthChanged(
                pipeline=PipelineId.OUTBOUND,
                service=ServiceKind.PLAYBACK,
                health=ServiceHealth.UNAVAILABLE,
                detail=str(error),
            ),
            PlaybackCancelled(
                pipeline=PipelineId.OUTBOUND,
                reason=PlaybackStopReason.ERROR,
                played_ms=0.0,
            ),
            ErrorOccurred(
                pipeline=PipelineId.OUTBOUND,
                source="prompter playback",
                message=str(error),
                recoverable=True,
            ),
        )
