"""Speech synthesis providers."""

from services.tts.edge_provider import EdgeTextToSpeechProvider
from services.tts.mock_provider import MockTextToSpeechProvider
from services.tts.piper_provider import PiperTextToSpeechProvider
from services.tts.tts_provider import TextToSpeechProvider
from services.tts.voice_pool import PiperVoicePool, VoiceSpec

__all__ = [
    "EdgeTextToSpeechProvider",
    "MockTextToSpeechProvider",
    "PiperTextToSpeechProvider",
    "PiperVoicePool",
    "TextToSpeechProvider",
    "VoiceSpec",
]
