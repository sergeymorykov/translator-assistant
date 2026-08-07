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

# Conversation context
CONVERSATION_CONTEXT_SIZE = 10

# Speech recognition
MIN_TRANSCRIPT_CONFIDENCE = 0.5

# Latency monitor
LATENCY_SAMPLE_TTL_MS = 30000
