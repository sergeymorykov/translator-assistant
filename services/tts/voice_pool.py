"""The Piper voice both the prompter and its warm-up speak with.

Loading is lazy and happens once: the application must start without waiting for
a voice, and downloading one on first run takes a while. Everything about
finding, fetching and holding the model lives here, so the provider itself is
only about streaming.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from config import settings
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError

logger = logging.getLogger(__name__)

_WARM_UP_TEXT = "Ready."
"""Short enough to cost nothing, long enough to build the whole graph."""


@dataclass(frozen=True, slots=True)
class VoiceSpec:
    """Which voice to speak with and where its files live."""

    name: str = settings.PIPER_VOICE
    directory: Path = settings.PIPER_VOICE_DIR

    @property
    def model_path(self) -> Path:
        """The ONNX file Piper loads; its ``.json`` sits next to it."""
        return self.directory / f"{self.name}.onnx"

    @property
    def config_path(self) -> Path:
        """The settings Piper loads with the model. A voice is both files."""
        return self.directory / f"{self.name}.onnx.json"

    def is_downloaded(self) -> bool:
        """Whether the whole voice is on disk, not merely the start of it.

        A method rather than a property, and not only for style: it asks the
        filesystem every time it is called, and the answer changes underneath
        the caller when a download finishes between two of those calls.
        """
        return self.model_path.is_file() and self.config_path.is_file()

    @property
    def install_hint(self) -> str:
        """What the user can run when the download fails."""
        return f"python -m piper.download_voices {self.name} --download-dir {self.directory}"


class PiperVoicePool:
    """Holds the one voice the prompter speaks with."""

    def __init__(self, spec: VoiceSpec | None = None) -> None:
        self._spec = spec or VoiceSpec()
        self._voice: Any | None = None
        self._lock = threading.Lock()
        self._failure: str | None = None

    @property
    def spec(self) -> VoiceSpec:
        """The requested configuration."""
        return self._spec

    @property
    def is_loaded(self) -> bool:
        """Whether the voice is in memory."""
        return self._voice is not None

    def acquire(self) -> Any:
        """Return the voice, loading it on first use. Blocking."""
        if self._voice is not None:
            return self._voice
        with self._lock:
            if self._voice is None:
                self._voice = self._load()
            return self._voice

    def release(self) -> None:
        """Drop the voice so its memory can be reclaimed."""
        with self._lock:
            self._voice = None
            self._failure = None

    def synthesis_config(self, speed: float) -> Any:
        """Piper's per-request settings for the requested tempo.

        Piper scales duration rather than tempo, so a faster prompt is a shorter
        length scale.
        """
        from piper import SynthesisConfig

        return SynthesisConfig(length_scale=1.0 / speed)

    # -- internals ---------------------------------------------------------

    def _load(self) -> Any:
        if self._failure is not None:
            raise ProviderUnavailableError(ServiceKind.TTS, self._failure)
        try:
            from piper import PiperVoice
        except ImportError as error:
            self._fail(f"piper-tts is not installed ({error})")
        path = self._ensure_downloaded()
        try:
            logger.info("Loading Piper voice %s", self._spec.name)
            voice = PiperVoice.load(str(path))
            _warm_up(voice)
        except Exception as error:
            self._fail(f"could not load the voice {self._spec.name}: {error}")
        logger.info("Piper voice %s ready", self._spec.name)
        return voice

    def _ensure_downloaded(self) -> Path:
        """Fetch the voice on first run; a missing file is not a failure yet.

        A voice is two files, and a download interrupted between them - by
        closing the window during a first start, which is exactly when it
        happens - leaves one. Judging by the model alone made that state
        permanent: every later start found the ``.onnx``, decided the voice was
        there, and failed on the ``.json`` nothing would ever fetch again.
        """
        path = self._spec.model_path
        if self._spec.is_downloaded():
            return path
        self._discard_partial()
        try:
            from piper.download_voices import download_voice

            path.parent.mkdir(parents=True, exist_ok=True)
            logger.info("Downloading Piper voice %s", self._spec.name)
            download_voice(self._spec.name, path.parent)
        except Exception as error:
            self._fail(
                f"the voice {self._spec.name} is missing and could not be downloaded "
                f"({error}); run: {self._spec.install_hint}"
            )
        if not self._spec.is_downloaded():
            self._fail(
                f"the download left the voice {self._spec.name} incomplete; "
                f"run: {self._spec.install_hint}"
            )
        return path

    def _discard_partial(self) -> None:
        """Clear half a voice, so the download has somewhere clean to land."""
        for path in (self._spec.model_path, self._spec.config_path):
            if path.is_file():
                logger.info("Discarding an incomplete voice: %s", path.name)
                path.unlink(missing_ok=True)

    def _fail(self, message: str) -> NoReturn:
        """Remember the failure, so every later phrase fails fast and quietly."""
        self._failure = message
        raise ProviderUnavailableError(ServiceKind.TTS, message)


def _warm_up(voice: Any) -> None:
    """Speak one word before declaring the voice usable.

    Constructing the voice is not proof that it works, and the first call also
    pays for the ONNX session; neither belongs in the user's first phrase.
    """
    for _ in voice.synthesize(_WARM_UP_TEXT):
        pass
