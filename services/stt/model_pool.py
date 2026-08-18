"""Shared Whisper model.

Whisper is multilingual - the language is an argument, not a property of the
model - so both pipelines share one instance instead of loading two. That halves
the memory and the start-up time for the same result, and ``faster-whisper``
serves several threads through ``num_workers``.

Loading is lazy: the application must start without waiting for a model, and
downloading one on first run can take minutes.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import settings
from core.models.health import ServiceKind
from services.errors import ProviderUnavailableError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Resolved:
    """A concrete model, device and precision."""

    size: str
    device: str
    compute_type: str


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Which model to load and where to run it."""

    size: str = settings.WHISPER_MODEL_SIZE
    device: str = settings.WHISPER_DEVICE
    compute_type: str = settings.WHISPER_COMPUTE_TYPE
    workers: int = 2

    def resolve(self) -> Resolved:
        """Replace every ``auto`` with a real choice.

        The model size follows the device: measured here, ``small`` needs
        2.05 s per phrase on the CPU but 0.13 s on the GPU, so a machine with a
        GPU should not be paying for accuracy it can easily afford.
        """
        # Before anything imports CTranslate2, which loads the CUDA libraries.
        _register_cuda_libraries()
        device = self.device
        if device == "auto":
            device = "cuda" if _cuda_available() else "cpu"
        compute = self.compute_type
        if compute == "auto":
            compute = "float16" if device == "cuda" else "int8"
        size = self.size
        if size == "auto":
            size = settings.WHISPER_MODEL_ON_GPU if device == "cuda" else (
                settings.WHISPER_MODEL_ON_CPU
            )
        return Resolved(size=size, device=device, compute_type=compute)

    def resolve_for_cpu(self) -> Resolved:
        """The CPU choice, used when the GPU turns out to be unusable.

        The size is re-picked too: a model chosen because a GPU was expected
        would be too slow once that expectation fails.
        """
        size = self.size if self.size != "auto" else settings.WHISPER_MODEL_ON_CPU
        return Resolved(size=size, device="cpu", compute_type="int8")


class WhisperModelPool:
    """Holds the one model both pipelines transcribe with."""

    def __init__(self, spec: ModelSpec | None = None) -> None:
        self._spec = spec or ModelSpec()
        self._model: Any | None = None
        self._lock = threading.Lock()
        self._failure: str | None = None

    @property
    def spec(self) -> ModelSpec:
        """The requested configuration."""
        return self._spec

    @property
    def is_loaded(self) -> bool:
        """Whether the model is in memory."""
        return self._model is not None

    def acquire(self) -> Any:
        """Return the model, loading it on first use. Blocking."""
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                self._model = self._load()
            return self._model

    def release(self) -> None:
        """Drop the model so its memory can be reclaimed."""
        with self._lock:
            self._model = None
            self._failure = None

    def _load(self) -> Any:
        if self._failure is not None:
            raise ProviderUnavailableError(ServiceKind.STT, self._failure)
        wanted = self._spec.resolve()
        try:
            return self._build(wanted)
        except Exception as error:
            if wanted.device == "cpu":
                self._fail(wanted.size, error)
            logger.warning(
                "Whisper on %s failed (%s); falling back to CPU", wanted.device, error
            )
            fallback = self._spec.resolve_for_cpu()
            try:
                return self._build(fallback)
            except Exception as cpu_error:
                self._fail(fallback.size, cpu_error)

    def _fail(self, size: str, error: BaseException) -> None:
        self._failure = f"could not load Whisper {size}: {error}"
        raise ProviderUnavailableError(ServiceKind.STT, self._failure) from error

    def _build(self, wanted: Resolved) -> Any:
        if wanted.device == "cuda":
            _register_cuda_libraries()
        from faster_whisper import WhisperModel

        logger.info(
            "Loading Whisper %s on %s (%s)", wanted.size, wanted.device, wanted.compute_type
        )
        model = WhisperModel(
            wanted.size,
            device=wanted.device,
            compute_type=wanted.compute_type,
            num_workers=self._spec.workers,
        )
        _warm_up(model)
        logger.info("Whisper %s ready on %s", wanted.size, wanted.device)
        return model


def _warm_up(model: Any) -> None:
    """Run one tiny transcription before declaring the model usable.

    Constructing the model is not proof that it works: with a GPU present but
    the CUDA runtime libraries missing, construction succeeds and the failure
    only appears on the first real utterance. Warming up also removes the
    first-call penalty from the user's first phrase.
    """
    import numpy as np

    silence = np.zeros(settings.AUDIO_SAMPLE_RATE // 2, dtype=np.float32)
    segments, _ = model.transcribe(silence, language="en", beam_size=1)
    list(segments)


_CUDA_PACKAGES = ("nvidia.cublas", "nvidia.cudnn", "nvidia.cuda_runtime", "nvidia.cuda_nvrtc")


_cuda_registered = False


def _register_cuda_libraries() -> None:
    """Make pip-installed CUDA libraries findable on Windows.

    ``pip install nvidia-cublas-cu12`` puts the DLLs inside the package rather
    than anywhere Windows looks, so without this the GPU stays unusable even
    though the libraries are installed.

    Both mechanisms are needed: ``add_dll_directory`` covers loads that go
    through the modern search flags, and PATH covers the plain ``LoadLibrary``
    that CTranslate2 uses for cuBLAS. It must run before CTranslate2 is
    imported, because that import loads the libraries.
    """
    global _cuda_registered
    if _cuda_registered or os.name != "nt":
        return
    _cuda_registered = True
    additions: list[str] = []
    for directory in _cuda_dirs():
        additions.append(str(directory))
        try:
            os.add_dll_directory(str(directory))
        except OSError:  # already registered or vanished
            logger.debug("Could not register %s for DLL search", directory)
    if additions:
        os.environ["PATH"] = os.pathsep.join([*additions, os.environ.get("PATH", "")])
        logger.debug("Registered %d CUDA library directory(ies)", len(additions))


def _cuda_dirs() -> tuple[Path, ...]:
    """Where the CUDA DLLs are, however the application was started.

    In a build there are no packages to look inside: PyInstaller has already
    flattened the DLLs next to the interpreter, and that one directory is what
    has to be registered instead.
    """
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", settings.ROOT_DIR))
        return (bundled,) if bundled.is_dir() else ()
    found: list[Path] = []
    for package in _CUDA_PACKAGES:
        found.extend(_package_bin_dirs(package))
    return tuple(found)


def _package_bin_dirs(package: str) -> tuple[Path, ...]:
    """The ``bin`` directories a CUDA package ships its DLLs in."""
    try:
        spec = importlib.util.find_spec(package)
    except (ImportError, ValueError):
        return ()
    if spec is None or not spec.submodule_search_locations:
        return ()
    root = Path(next(iter(spec.submodule_search_locations)))
    return tuple(path for path in (root / "bin", root) if path.is_dir())


def _cuda_available() -> bool:
    """True when a GPU can actually be used, not merely present.

    The CUDA runtime libraries are a separate install, so a visible device does
    not mean a usable one.
    """
    try:
        import ctranslate2

        return bool(ctranslate2.get_cuda_device_count())
    except Exception:
        return False
