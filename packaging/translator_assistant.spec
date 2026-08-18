# PyInstaller build of the assistant. Run it through packaging/build.py.
#
# A one-folder build, not a single file. The application loads a Whisper model,
# a voice and CUDA libraries by path at runtime, and a single-file build unpacks
# itself into a temporary directory on every start - which moves those paths,
# costs seconds before the window appears, and leaves the downloaded models
# somewhere that is deleted afterwards.
#
# What is deliberately not bundled:
#
#   .env         - it holds the API key. The build is a folder that gets copied
#                  around; a key inside it travels with every copy. The
#                  application reads the file from beside the executable, so it
#                  is put there by hand once.
#   models/      - the Whisper model and the Piper voices are hundreds of
#                  megabytes and are downloaded on first use into the same
#                  place either way.
#   conversations/ - what was said in a meeting.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent

WITH_GPU = os.environ.get("TRANSLATOR_BUILD_GPU") == "1"
"""Set by ``build.py --gpu``. See the note where the libraries are collected."""

# Loaded by ctypes or by a runtime lookup rather than imported, so the analysis
# does not see them by itself.
BINARIES = [
    *collect_dynamic_libs("ctranslate2"),
    *collect_dynamic_libs("onnxruntime"),
]

# The CUDA runtime, which is what lets Whisper use the GPU: large-v3-turbo at
# 21.7% word error against base's 31.6% on the CPU. It is optional because of
# what it costs - cuBLAS and cuDNN together are several times the size of
# everything else in the build - and because a machine without an NVIDIA card
# gains nothing from carrying them. Without them the application falls back to
# the CPU on its own, exactly as it does from source.
#
# Collected flat, next to the interpreter, which is where model_pool looks for
# them when it is running from a build.
if WITH_GPU:
    for package in ("nvidia.cublas", "nvidia.cudnn", "nvidia.cuda_runtime"):
        BINARIES += [(source, ".") for source, _ in collect_dynamic_libs(package)]

# Silero is a model file inside its package, not an import: without it the
# application falls back to the energy detector, which reports a quiet room as
# speech and makes recognition invent phrases from it.
DATAS = collect_data_files("pysilero_vad")

# The pronunciation rules Piper turns text into phonemes with. They are read by
# a native module, which does not raise a Python exception when they are absent
# - it takes the process with it. Measured: the first build reached "Loading
# Piper voice" and the window vanished with nothing in the log after it.
#
# Only the data: the package also carries a Hebrew model, an Arabic one, an
# image folder and the training code, none of which this application can reach.
DATAS += collect_data_files("piper", includes=["espeak-ng-data/**"])

# Imported by name at the moment they are first needed, which is the point of
# the provider protocols: an engine that is not installed is simply not used.
HIDDEN = [
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "piper",
    "pysilero_vad",
    "edge_tts",
    "av",
    "soundcard",
    "anthropic",
    "qasync",
]

analysis = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=BINARIES,
    datas=DATAS,
    hiddenimports=HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Qt ships more than one interface toolkit and more than one web engine;
    # none of them is used here and each costs tens of megabytes.
    excludes=[
        "tkinter",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.Qt3DCore",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "matplotlib",
        "pytest",
    ],
    noarchive=False,
    optimize=0,
)

archive = PYZ(analysis.pure)

executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="TranslatorAssistant",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # A window application: a console behind it would be one more thing on a
    # shared screen, and everything worth reading goes to logs/ anyway.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

collection = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="TranslatorAssistant",
)
