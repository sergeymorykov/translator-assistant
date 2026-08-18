"""Build the Windows folder the application ships as.

    python packaging/build.py           the application, recognizing on the CPU
    python packaging/build.py --gpu     the same, carrying the CUDA runtime

Produces ``dist/TranslatorAssistant/``, with ``TranslatorAssistant.exe`` inside
it. The whole folder is the application: the executable alone will not run.

``--gpu`` is what lets Whisper use an NVIDIA card, and it is a choice rather
than a default because of the size: cuBLAS and cuDNN together are several times
the rest of the build. Measured here, the GPU buys large-v3-turbo at 21.7% word
error against base's 31.6% on the CPU. Without them the application falls back
to the CPU on its own.

The build carries no secrets and no models. What has to be put beside the
executable afterwards is written out at the end, because a build that silently
lacks its API key looks like a build that cannot translate.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "translator_assistant.spec"
DIST = ROOT / "dist"
WORK = ROOT / "build"

_AFTERWARDS = """
Built: {folder}

Before the first run, put next to TranslatorAssistant.exe:

  .env   with TRANSLATOR_API_BASE_URL and TRANSLATOR_API_KEY

It is deliberately not part of the build: the folder gets copied around, and a
key inside it would travel with every copy.

The Whisper model and the voices are downloaded on first use, into models/ beside
the executable. The first start is therefore slow and needs a network; every
start after it is not.
"""


def build(*, with_gpu: bool = False) -> int:
    """Run PyInstaller against the spec, from a clean working directory."""
    if not _installed():
        print('PyInstaller is not installed. Run: pip install -e ".[build]"')
        return 1
    for directory in (DIST, WORK):
        shutil.rmtree(directory, ignore_errors=True)
    environment = dict(os.environ, TRANSLATOR_BUILD_GPU="1" if with_gpu else "0")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            str(SPEC),
            "--distpath",
            str(DIST),
            "--workpath",
            str(WORK),
            "--noconfirm",
            "--clean",
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    )
    if completed.returncode != 0:
        return completed.returncode
    print(_AFTERWARDS.format(folder=DIST / "TranslatorAssistant"))
    return 0


def _installed() -> bool:
    """Whether the build tool is available at all."""
    import importlib.util

    return importlib.util.find_spec("PyInstaller") is not None


if __name__ == "__main__":
    raise SystemExit(build(with_gpu="--gpu" in sys.argv[1:]))
