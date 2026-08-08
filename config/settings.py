from pathlib import Path

PROJECT_NAME = "AI Meeting Interpreter"

VERSION = "0.1.0"

TARGET_LANGUAGE = "en"

SOURCE_LANGUAGE = "ru"

TARGET_LATENCY_MS = 2000

ROOT_DIR = Path(__file__).resolve().parent.parent

# Logging
LOG_DIR = ROOT_DIR / "logs"

LOG_LEVEL = "INFO"

LOG_FILE_MAX_BYTES = 5 * 1024 * 1024

LOG_FILE_BACKUP_COUNT = 3

# EventBus
EVENT_QUEUE_MAXSIZE = 256

# Audio
AUDIO_SAMPLE_RATE = 16000

AUDIO_CHANNELS = 1

# Prompter
PROMPTER_ENABLED_BY_DEFAULT = True

# Speech synthesis. "auto" prefers the local engine, then the network one, then
# the mock. Piper is preferred because it is local: the translation endpoint
# already spends the whole latency budget, so the prompter must not add a
# network round trip on top of it.
TTS_ENGINE = "auto"

# A Piper voice is two files, "<name>.onnx" and "<name>.onnx.json", downloaded
# on first use. "lessac" is the reference English voice; "medium" is the quality
# tier that stays comfortably faster than realtime on a CPU.
PIPER_VOICE = "en_US-lessac-medium"

PIPER_VOICE_DIR = ROOT_DIR / "models" / "piper"

EDGE_VOICE = "en-US-AriaNeural"

# How much audio one playback block carries. Small enough that the first block
# starts the sound almost immediately and a barge-in falls silent within a
# block, large enough not to flood the bus with events.
TTS_CHUNK_MS = 40.0

# Playback tempo of the prompter; 1.0 is the voice's own. The user repeats the
# phrase out loud, so being able to slow it down is the point of the control.
PROMPTER_SPEED = 1.0

PROMPTER_MIN_SPEED = 0.5

PROMPTER_MAX_SPEED = 1.5

# Granularity of the control. Finer than this is below what the ear resolves in
# a spoken phrase, and it only makes the slider harder to land on 1.0.
PROMPTER_SPEED_STEP = 0.05

# Conversation context: how many turns the translator is shown. Bounded on
# purpose - a longer history costs tokens and dilutes the phrase being
# translated rather than helping it.
CONVERSATION_CONTEXT_SIZE = 10

# The whole meeting, kept for the log panel and the export. This cap is a
# safety net against a session that is never stopped, not an expected limit:
# two hours of conversation is a few hundred turns.
CONVERSATION_LOG_LIMIT = 5000

EXPORT_DIR = ROOT_DIR / "conversations"

# Translation. Model IDs follow the configured endpoint's naming, which may
# differ from Anthropic's own (e.g. "claude-sonnet-4.6" vs "claude-sonnet-4-6").
# Measured on the configured endpoint: sonnet translated all six probe phrases
# correctly in both directions; haiku was repeatedly hijacked by the endpoint's
# injected system prompt and answered as an assistant instead of translating.
TRANSLATION_MODEL = "claude-sonnet-4.6"

# One utterance is short; this only bounds a runaway reply.
TRANSLATION_MAX_TOKENS = 512

# Measured latency was 2.2-4.4 s, so the timeout has to sit well above it.
TRANSLATION_TIMEOUT_S = 20.0

# Speech recognition
MIN_TRANSCRIPT_CONFIDENCE = 0.5

# Whisper. Measured here on noisy synthesized speech, GPU float16 unless noted:
#   model             mean WER   speed   VRAM
#   base              31.6%      60x     347 MiB   (5.6x on CPU int8)
#   small             32.2%      30x     763 MiB   (1.9x on CPU int8)
#   medium            28.9%      18x     2107 MiB
#   large-v3-turbo    21.7%      26x     2235 MiB
#
# "auto" picks by device. On a GPU the speed of every model is far inside the
# budget, so the choice is about accuracy: turbo was the only one to keep
# "асинхронный" intact, where smaller models produced "синхронный" - an
# inversion that would travel straight into the translation.
# On a CPU the ranking is reversed by speed: anything above "base" spends the
# whole latency budget.
WHISPER_MODEL_SIZE = "auto"

WHISPER_MODEL_ON_GPU = "large-v3-turbo"

WHISPER_MODEL_ON_CPU = "base"

# "auto" picks CUDA when the runtime libraries are actually usable, else CPU.
WHISPER_DEVICE = "auto"

# "auto" means float16 on GPU and int8 on CPU.
WHISPER_COMPUTE_TYPE = "auto"

# Latency monitor
LATENCY_SAMPLE_TTL_MS = 30000

# Voice activity detection.
# How long a pause may last before an utterance is considered finished. It is
# paid twice: once as latency, once as the risk of cutting a phrase in half.
# 700 ms split "computer science" across two utterances in testing, so the
# budget freed by faster recognition is spent here instead.
VAD_SILENCE_TO_END_MS = 900.0

# Shorter bursts are noise, not speech.
VAD_MIN_UTTERANCE_MS = 300.0

# Nobody speaks one sentence for this long without a pause worth cutting at.
VAD_MAX_UTTERANCE_MS = 15000.0
