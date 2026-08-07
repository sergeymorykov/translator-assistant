"""Speech synthesis providers."""

from services.tts.mock_provider import MockTextToSpeechProvider
from services.tts.tts_provider import TextToSpeechProvider

__all__ = ["MockTextToSpeechProvider", "TextToSpeechProvider"]
