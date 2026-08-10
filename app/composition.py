"""Application assembly.

Everything is wired here rather than in ``main.py`` so that tests and a future
headless mode can build the same object graph without a window.

Providers are passed in, never imported by the pipeline: swapping a mock for
Whisper, Claude or Piper is a change in this file only.
"""

from __future__ import annotations

import logging
from types import TracebackType

from app.audio_stack import AudioStack
from app.providers import Providers, build_providers
from config import settings
from core.event_bus import EventBus
from pipeline.controller import PipelineController
from pipeline.practice import PracticeSession
from services.conversation import ConversationExporter, ConversationMemory
from services.latency import LatencyMonitor
from services.meeting import MeetingBrief
from services.practice.voice import AgentVoice, build_agent_voice
from services.simulation import ScriptedInput
from services.text_desk import TextDesk

logger = logging.getLogger(__name__)


class Application:
    """The assembled object graph, started and stopped as a unit."""

    def __init__(
        self,
        *,
        providers: Providers | None = None,
        context_size: int = settings.CONVERSATION_CONTEXT_SIZE,
        audio: bool = True,
        recognition: bool = True,
        translation: bool = True,
    ) -> None:
        self.bus = EventBus()
        self.providers = providers or build_providers(
            recognition=recognition, translation=translation
        )
        self.audio: AudioStack | None = self._build_audio() if audio else None
        """None when running without sound hardware; typed input still works."""
        self.memory = ConversationMemory(self.bus, size=context_size)
        self.brief = MeetingBrief(self.bus)
        self.exporter = ConversationExporter(self.bus, self.memory)
        self.latency = LatencyMonitor(self.bus)
        self.scripted_input = self._build_scripted_input()
        self.practice = self._build_practice()
        # Always assembled, even without an endpoint: a desk that says it cannot
        # work is something the window can show, a button that does nothing is not.
        self.text_desk = TextDesk(self.bus, provider=self.providers.text_desk)
        self.controller = PipelineController(
            self.bus,
            inbound_stt=self.providers.inbound_stt,
            outbound_stt=self.providers.outbound_stt,
            translator=self.providers.translator,
            tts=self.providers.tts,
            answerer=self.providers.answerer,
            brief=self.brief,
        )

    def _build_scripted_input(self) -> ScriptedInput | None:
        """Typed input needs a recognizer that accepts phrases."""
        inbound = self.providers.inbound_script
        outbound = self.providers.outbound_script
        if inbound is None or outbound is None:
            return None
        return ScriptedInput(self.bus, inbound_stt=inbound, outbound_stt=outbound)

    def _build_practice(self) -> PracticeSession | None:
        """Rehearsal needs someone to ask and something to listen with."""
        interviewer = self.providers.interviewer
        listener = self.providers.practice_stt
        if interviewer is None or listener is None:
            return None
        return PracticeSession(
            self.bus,
            interviewer=interviewer,
            brief=self.brief,
            listener=listener,
            voice=AgentVoice(self.bus, build_agent_voice()),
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
        self.brief.start()
        self.exporter.start()
        self.latency.start()
        if self.scripted_input is not None:
            self.scripted_input.start()
        if self.practice is not None:
            self.practice.start()
        self.text_desk.start()
        self.controller.attach()
        await self.controller.start()
        if self.audio is not None:
            self.audio.start()
        # After the pipelines are live: loading a model can take minutes on the
        # first run, and the interface should already be usable by then.
        await self.providers.preload()
        logger.info("%s %s started", settings.PROJECT_NAME, settings.VERSION)

    async def stop(self) -> None:
        """Stop everything in reverse order and release the providers."""
        if self.audio is not None:
            self.audio.stop()
        await self.controller.stop()
        self.controller.detach()
        self.text_desk.stop()
        if self.practice is not None:
            self.practice.stop()
        if self.scripted_input is not None:
            self.scripted_input.stop()
        self.latency.stop()
        self.exporter.stop()
        self.brief.stop()
        self.memory.stop()
        await self.bus.stop()
        await self.providers.aclose()
        logger.info("%s stopped", settings.PROJECT_NAME)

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
