"""Choosing which engines the application runs on.

The pipeline never learns which one it got: everything below is hidden behind
the provider protocols.
"""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass

from config import credentials, settings
from core.models.enums import Language
from services.answer.answer_provider import AnswerProvider
from services.answer.claude_answerer import ClaudeAnswerProvider
from services.preloadable import PreloadableProvider
from services.simulation.scripted_input import ScriptedRecognizer
from services.stt.mock_provider import MockSpeechToTextProvider
from services.stt.model_pool import ModelSpec, WhisperModelPool
from services.stt.scripted_provider import ScriptedSpeechToTextProvider
from services.stt.stt_provider import SpeechToTextProvider
from services.stt.whisper_provider import WhisperSpeechToTextProvider
from services.translation.claude_translator import ClaudeTranslationProvider
from services.translation.mock_translator import MockTranslationProvider
from services.translation.translator import TranslationProvider
from services.tts.edge_provider import EdgeTextToSpeechProvider
from services.tts.mock_provider import MockTextToSpeechProvider
from services.tts.piper_provider import PiperTextToSpeechProvider
from services.tts.tts_provider import TextToSpeechProvider
from services.tts.voice_pool import PiperVoicePool

logger = logging.getLogger(__name__)

_PIPER = "piper"
_EDGE = "edge"
_MOCK = "mock"


@dataclass(frozen=True, slots=True)
class Providers:
    """The engine set the application was assembled with."""

    inbound_stt: SpeechToTextProvider
    outbound_stt: SpeechToTextProvider
    translator: TranslationProvider
    tts: TextToSpeechProvider
    answerer: AnswerProvider | None = None
    """None when replies cannot be suggested; the pipeline then only translates."""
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

        Returns False when recognition could not be loaded; the application
        still runs, it just cannot transcribe. A voice that fails to load is not
        part of that answer: it costs the user the prompter's voice, not the
        conversation, and the pipeline degrades to text on its own.
        """
        ready = True
        for provider in (self.inbound_stt, self.outbound_stt):
            if isinstance(provider, PreloadableProvider):
                ready = await provider.preload() and ready
        if isinstance(self.tts, PreloadableProvider) and not await self.tts.preload():
            logger.warning("The voice could not be loaded; the prompter stays text only")
        if isinstance(self.translator, PreloadableProvider) and not await self.translator.preload():
            logger.warning("Translation is unavailable; the recognized text is what is shown")
        await self._preload_answerer()
        return ready

    async def _preload_answerer(self) -> None:
        """Warm up suggestions, when they are available at all."""
        answerer = self.answerer
        if answerer is None:
            return
        if isinstance(answerer, PreloadableProvider) and not await answerer.preload():
            logger.warning("Replies cannot be suggested; the conversation is still translated")

    async def aclose(self) -> None:
        """Release every engine."""
        for provider in (self.inbound_stt, self.outbound_stt, self.translator, self.tts):
            await provider.aclose()
        if self.answerer is not None:
            await self.answerer.aclose()


def build_providers(
    *,
    recognition: bool = True,
    translation: bool = True,
    synthesis: bool = True,
    chunk_delay: float = 0.005,
    model: ModelSpec | None = None,
    engine: str = settings.TTS_ENGINE,
) -> Providers:
    """Assemble the engines.

    Speech recognition is wrapped so that typed input reaches the pipeline the
    same way speech does, instead of bypassing it.
    """
    translator = _build_translator(translation, chunk_delay)
    answerer = _build_answerer(translation)
    tts = _build_tts(engine if synthesis else _MOCK, chunk_delay)
    if not recognition:
        return _replayed_providers(translator, tts, answerer, chunk_delay)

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
        answerer=answerer,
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


def _build_answerer(enabled: bool) -> AnswerProvider | None:
    """Claude when it is configured, nothing otherwise.

    Nothing rather than a mock: a suggested reply is read out loud by the user,
    so a placeholder one would be worse than none at all.
    """
    if not enabled or not credentials.is_configured():
        return None
    return ClaudeAnswerProvider()


def _build_tts(engine: str, chunk_delay: float) -> TextToSpeechProvider:
    """The voice the prompter speaks with.

    A missing engine is not a failure: the application runs on the tone the mock
    produces, and the English text is on screen either way.
    """
    resolved = _resolve_engine(engine)
    if resolved == _PIPER:
        return PiperTextToSpeechProvider(PiperVoicePool())
    if resolved == _EDGE:
        return EdgeTextToSpeechProvider()
    return MockTextToSpeechProvider(chunk_delay=chunk_delay)


def _resolve_engine(engine: str) -> str:
    """Turn ``auto`` into a real choice: local first, then online, then mock."""
    if engine != "auto":
        return engine
    for candidate, packages in ((_PIPER, ("piper",)), (_EDGE, ("edge_tts", "av"))):
        if all(_installed(package) for package in packages):
            return candidate
    logger.warning(
        "No speech synthesis engine is installed; the prompter will play a tone. "
        'Install one with pip install -e ".[piper]"'
    )
    return _MOCK


def _installed(package: str) -> bool:
    """Whether a package can be imported without importing it."""
    try:
        return importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        return False


def _replayed_providers(
    translator: TranslationProvider,
    tts: TextToSpeechProvider,
    answerer: AnswerProvider | None,
    chunk_delay: float,
) -> Providers:
    """Engines that replay what they are told, for tests and demonstrations."""
    inbound = MockSpeechToTextProvider(Language.EN, chunk_delay=chunk_delay)
    outbound = MockSpeechToTextProvider(Language.RU, chunk_delay=chunk_delay)
    return Providers(
        inbound_stt=inbound,
        outbound_stt=outbound,
        translator=translator,
        tts=tts,
        answerer=answerer,
        inbound_script=inbound,
        outbound_script=outbound,
    )
