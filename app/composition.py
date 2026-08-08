"""Application assembly.

Everything is wired here rather than in ``main.py`` so that tests and a future
headless mode can build the same object graph without a window.

Providers are passed in, never imported by the pipeline: swapping a mock for
Whisper, Claude or Piper is a change in this file only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from types import TracebackType

from app.audio_stack import AudioStack
from config import settings
from core.event_bus import EventBus
from core.models.enums import Language
from pipeline.controller import PipelineController
from services.conversation import ConversationMemory
from services.latency import LatencyMonitor
from services.simulation import ScriptedInput
from services.stt.mock_provider import MockSpeechToTextProvider
from services.translation.mock_translator import MockTranslationProvider
from services.tts.mock_provider import MockTextToSpeechProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MockProviders:
    """The provider set used until the real engines arrive in later phases."""

    inbound_stt: MockSpeechToTextProvider
    outbound_stt: MockSpeechToTextProvider
    translator: MockTranslationProvider
    tts: MockTextToSpeechProvider

    @classmethod
    def create(cls, *, chunk_delay: float = 0.005) -> MockProviders:
        """Build providers whose pacing resembles real engines.

        The delay is deliberately small: it should make streaming visible
        without spending the latency budget the real engines will need.
        """
        return cls(
            inbound_stt=MockSpeechToTextProvider(Language.EN, chunk_delay=chunk_delay),
            outbound_stt=MockSpeechToTextProvider(Language.RU, chunk_delay=chunk_delay),
            translator=MockTranslationProvider(chunk_delay=chunk_delay),
            tts=MockTextToSpeechProvider(chunk_delay=chunk_delay),
        )


class Application:
    """The assembled object graph, started and stopped as a unit."""

    def __init__(
        self,
        *,
        providers: MockProviders | None = None,
        context_size: int = settings.CONVERSATION_CONTEXT_SIZE,
        audio: bool = True,
    ) -> None:
        self.bus = EventBus()
        self.providers = providers or MockProviders.create()
        self.audio: AudioStack | None = self._build_audio() if audio else None
        """None when running without sound hardware; typed input still works."""
        self.memory = ConversationMemory(self.bus, size=context_size)
        self.latency = LatencyMonitor(self.bus)
        self.scripted_input = ScriptedInput(
            self.bus,
            inbound_stt=self.providers.inbound_stt,
            outbound_stt=self.providers.outbound_stt,
        )
        self.controller = PipelineController(
            self.bus,
            inbound_stt=self.providers.inbound_stt,
            outbound_stt=self.providers.outbound_stt,
            translator=self.providers.translator,
            tts=self.providers.tts,
        )

    def _build_audio(self) -> AudioStack | None:
        """Audio is optional: without it the typed input still drives everything."""
        try:
            from audio.soundcard_backend import SoundcardBackend

            return AudioStack(self.bus, SoundcardBackend())
        except Exception:
            logger.warning("Audio backend unavailable; continuing without it", exc_info=True)
            return None

    async def start(self) -> None:
        """Start the bus, the services and both pipelines."""
        await self.bus.start()
        self.memory.start()
        self.latency.start()
        self.scripted_input.start()
        self.controller.attach()
        await self.controller.start()
        if self.audio is not None:
            self.audio.start()
        logger.info("%s %s started", settings.PROJECT_NAME, settings.VERSION)

    async def stop(self) -> None:
        """Stop everything in reverse order and release the providers."""
        if self.audio is not None:
            self.audio.stop()
        await self.controller.stop()
        self.controller.detach()
        self.scripted_input.stop()
        self.latency.stop()
        self.memory.stop()
        await self.bus.stop()
        await self._close_providers()
        logger.info("%s stopped", settings.PROJECT_NAME)

    async def _close_providers(self) -> None:
        for provider in (
            self.providers.inbound_stt,
            self.providers.outbound_stt,
            self.providers.translator,
            self.providers.tts,
        ):
            await provider.aclose()

    async def __aenter__(self) -> Application:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.stop()
