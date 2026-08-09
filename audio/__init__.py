"""Audio layer: devices, capture, voice activity detection and playback."""

from audio.backend import AudioBackend, AudioBackendError, CaptureStream, PlaybackStream
from audio.capture import AudioCapture
from audio.devices import DeviceRegistry
from audio.playback import PrompterPlayback
from audio.playback_gate import PlaybackGate
from audio.segmenter import UtteranceSegmenter
from audio.vad import EnergyVoiceActivityDetector, VoiceActivityDetector, create_detector

__all__ = [
    "AudioBackend",
    "AudioBackendError",
    "AudioCapture",
    "CaptureStream",
    "DeviceRegistry",
    "EnergyVoiceActivityDetector",
    "PlaybackGate",
    "PlaybackStream",
    "PrompterPlayback",
    "UtteranceSegmenter",
    "VoiceActivityDetector",
    "create_detector",
]
