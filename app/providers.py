"""Choosing which engines the application runs on.

The pipeline never learns which one it got: everything below is hidden behind
the provider protocols.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from config import credentials
from core.models.enums import Language
from services.simulation.scripted_input import ScriptedRecognizer
from services.stt.mock_provider import MockSpeechToTextProvider
from services.stt.model_pool import ModelSpec, WhisperModelPool
from services.stt.scripted_provider import ScriptedSpeechToTextProvider
from services.stt.stt_provider import PreloadableProvider, SpeechToTextProvider
from services.stt.whisper_provider import WhisperSpeechToTextProvider
from services.translation.claude_translator import ClaudeTranslationProvider
from services.translation.mock_translator import MockTranslationProvider
from services.translation.translator import TranslationProvider
from services.tts.mock_provider import MockTextToSpeechProvider
from services.tts.tts_provider import TextToSpeechProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Providers:
    """The engine set the application was assembled with."""

    inbound_stt: SpeechToTextProvider
    outbound_stt: SpeechToTextProvider
    translator: TranslationProvider
    tts: TextToSpeechProvider
    recognition_pool: WhisperModelPool | None = None
    inbound_script: ScriptedRecognizer | None = None
    """The same recognizer, when it also accepts typed phrases."""
    outbound_script: ScriptedRecognizer | None = None

    @property
    def uses_real_recognition(self) -> bool:
        """Whether speech is transcribed by Whisper rather than replayed."""
        return self.recognition_pool is not None

    async def preload(self) -> bool:
        """Load and warm up anything heavy before the first utterance.

        Returns False when an engine could not be loaded; the application still
        runs, it just cannot transcribe.
        """
        ready = True
        for provider in (self.inbound_stt, self.outbound_stt):
            if isinstance(provider, PreloadableProvider):
                ready = await provider.preload() and ready
        return ready

    async def aclose(self) -> None:
        """Release every engine."""
        for provider in (self.inbound_stt, self.outbound_stt, self.translator, self.tts):
            await provider.aclose()


def build_providers(
    *,
    recognition: bool = True,
    translation: bool = True,
    chunk_delay: float = 0.005,
    model: ModelSpec | None = None,
) -> Providers:
    """Assemble the engines.

    Speech recognition is wrapped so that typed input reaches the pipeline the
    same way speech does, instead of bypassing it.
    """
    translator = _build_translator(translation, chunk_delay)
    tts = MockTextToSpeechProvider(chunk_delay=chunk_delay)
    if not recognition:
        return _replayed_providers(translator, tts, chunk_delay)

    pool = WhisperModelPool(model or ModelSpec())
    inbound_scripted = ScriptedSpeechToTextProvider(
        Language.EN, WhisperSpeechToTextProvider(Language.EN, pool)
    )
    outbound_scripted = ScriptedSpeechToTextProvider(
        Language.RU, WhisperSpeechToTextProvider(Language.RU, pool)
    )
    return Providers(
        inbound_stt=inbound_scripted,
        outbound_stt=outbound_scripted,
        translator=translator,
        tts=tts,
        recognition_pool=pool,
        inbound_script=inbound_scripted,
        outbound_script=outbound_scripted,
    )


def _build_translator(enabled: bool, chunk_delay: float) -> TranslationProvider:
    """Claude when it is configured, the deterministic mock otherwise.

    A missing key is not a failure: the application runs on the mock, which is
    also what the tests use.
    """
    if not enabled:
        return MockTranslationProvider(chunk_delay=chunk_delay)
    if not credentials.is_configured():
        logger.warning(
            "%s is not set; translation falls back to the mock provider",
            credentials.API_KEY_VARIABLE,
        )
        return MockTranslationProvider(chunk_delay=chunk_delay)
    return ClaudeTranslationProvider()


def _replayed_providers(
    translator: TranslationProvider, tts: TextToSpeechProvider, chunk_delay: float
) -> Providers:
    """Engines that replay what they are told, for tests and demonstrations."""
    inbound = MockSpeechToTextProvider(Language.EN, chunk_delay=chunk_delay)
    outbound = MockSpeechToTextProvider(Language.RU, chunk_delay=chunk_delay)
    return Providers(
        inbound_stt=inbound,
        outbound_stt=outbound,
        translator=translator,
        tts=tts,
        inbound_script=inbound,
        outbound_script=outbound,
    )
