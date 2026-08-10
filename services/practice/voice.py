"""The interviewer's voice.

A different voice from the prompter's, and that is the point: the question and
the reply suggested for it are both English sentences spoken into the same
headphones, and telling them apart by ear is what makes the rehearsal feel like
a conversation rather than a screen reading itself out.

Playback is not reimplemented. ``PrompterPlayback`` plays whatever arrives as
``SpeechAudioChunkReady``, so the blocks are published the same way; what is new
is saying that the machine is talking, which the gate needs in order to keep the
microphone from recording the question as the user's answer.
"""

from __future__ import annotations

import logging

from config import settings
from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.practice import AgentSpeaking
from core.events.prompter import SpeechAudioChunkReady
from pipeline.playback_clock import PlaybackClock
from services.errors import ProviderError
from services.tts.piper_provider import PiperTextToSpeechProvider
from services.tts.tts_provider import TextToSpeechProvider
from services.tts.voice_pool import PiperVoicePool, VoiceSpec

logger = logging.getLogger(__name__)


def build_agent_voice(voice: str = settings.AGENT_VOICE) -> TextToSpeechProvider:
    """The interviewer's own voice, loaded separately from the prompter's."""
    return PiperTextToSpeechProvider(PiperVoicePool(VoiceSpec(name=voice)))


class AgentVoice:
    """Speaks the interviewer's questions into the headphones."""

    def __init__(self, bus: EventBus, tts: TextToSpeechProvider) -> None:
        self._bus = bus
        self._tts = tts

    async def say(self, text: str) -> bool:
        """Speak one question, returning once it has been heard.

        Waiting for the sound rather than for synthesis is what lets the next
        step be "now answer": the user is not asked to reply to a question that
        is still playing.
        """
        if not text.strip():
            return False
        clock = PlaybackClock()
        self._bus.publish(AgentSpeaking(pipeline=PipelineId.INBOUND, speaking=True))
        try:
            async for frame in self._tts.synthesize(text):
                clock.add(frame.duration_ms)
                self._bus.publish(
                    SpeechAudioChunkReady(pipeline=PipelineId.OUTBOUND, frame=frame)
                )
            await clock.wait_out()
        except ProviderError as error:
            logger.warning("The interviewer has no voice: %s", error.message)
            return False
        finally:
            self._bus.publish(AgentSpeaking(pipeline=PipelineId.INBOUND, speaking=False))
        return True

    async def aclose(self) -> None:
        """Release the voice."""
        await self._tts.aclose()
