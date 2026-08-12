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

# Whether the application's windows are kept out of screen capture. On by
# default: sharing a screen otherwise shows the other participant subtitles of
# their own speech being translated back at them, beside the slide the user
# meant to show - a distraction they cannot move out of the way, because they
# are reading it. The windows stay on the physical display either way. A switch,
# not a rule: showing the panel on purpose has to stay possible.
HIDE_FROM_SCREEN_CAPTURE = True

# The key that brings the window back, and sends it away again. Needed because
# the taskbar button goes with the window: Alt+Tab still reaches a minimized
# assistant, but the task switcher is itself part of a shared screen and shows
# the application's name for as long as it is held.
#
# One modifier at least, then a letter, a digit or F1-F24. It is taken from every
# other program while the assistant runs, so it should be a combination nothing
# else wants; one already held is reported at start-up rather than failing quietly.
SHOW_WINDOW_HOTKEY = "Ctrl+Alt+A"

# Prompter
PROMPTER_ENABLED_BY_DEFAULT = True

# Whether the application listens to the user's own microphone.
#
# Off by default, and the reason is what happens when it is on: the microphone
# hears the user reading the suggested answer out loud, recognition transcribes
# it, translation translates it, and the prompter speaks the result - which the
# microphone hears again. Observed live, it filled the log with the user's own
# voice, produced invented phrases from silence, and drove the endpoint to a
# 47 second round trip.
#
# Nothing in the assistant's main job needs it: the questions come from the
# meeting, and the answers are read by the user, not by the application.
MICROPHONE_ENABLED_BY_DEFAULT = False

# Whether remote speech interrupts the prompter automatically.
#
# Off by default. The prompter plays into the headphones, and the same
# headphones are what the loopback captures, so its own voice comes back as the
# other participant talking - measured live, it cut phrases off after 0.4 s with
# nobody speaking. The stop button is the reliable version of the same thing.
BARGE_IN_ENABLED = False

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

# Measured latency was 2.2-4.4 s, so the timeout has to sit well above it. This
# one is the HTTP client's, which bounds the gap between reads rather than the
# length of the whole reply.
TRANSLATION_TIMEOUT_S = 20.0

# The whole translation, first byte to last. The client timeout above cannot do
# this: as long as pieces keep arriving, a stream can run indefinitely, and one
# reply was measured here at 32 s. A prompt that late is worse than none - the
# conversation has moved on, and the pipeline queue was held the whole time.
# Typical replies are 1.6-3.4 s, so this leaves ample room before giving up.
TRANSLATION_DEADLINE_S = 10.0

# Suggested replies. The same endpoint as translation, so the same caveats
# apply to the model name.
ANSWER_MODEL = TRANSLATION_MODEL

# Both languages of a short spoken reply, with room for the markers. A cap on
# runaway output, not the length: the prompt is what keeps answers short.
ANSWER_MAX_TOKENS = 400

# A suggestion is worth less the later it arrives, and the user is waiting to
# speak. Shorter than the translation deadline on purpose: past this the
# question has been answered by the silence.
ANSWER_DEADLINE_S = 8.0

# Whether the assistant offers replies at all. The user can switch it off during
# a meeting; the translation of what was said keeps working either way.
ANSWERS_ENABLED_BY_DEFAULT = True

# How much of the meeting notes is sent. Generous - notes are written once and
# cost little next to the endpoint's own injected prompt - but not unbounded.
MEETING_BRIEF_MAX_CHARS = 6000

# Rehearsal. The interviewer asks one short question at a time, so it needs
# less of everything than a suggested answer does.
INTERVIEWER_MODEL = TRANSLATION_MODEL

INTERVIEWER_MAX_TOKENS = 200

INTERVIEWER_DEADLINE_S = 8.0

# How long to wait for an answer before asking again. A person thinking is not a
# person who has nothing to say, so this is generous; the button moves on sooner.
PRACTICE_ANSWER_TIMEOUT_S = 60.0

# How long the rehearsal keeps listening after a fragment before deciding the
# answer is over. The segmenter ends an utterance after VAD_SILENCE_TO_END_MS,
# which is right for a meeting phrase and wrong for a rehearsed answer: a pause
# to think split one answer in two, and the second half arrived while the next
# question was being asked and was recorded as the answer to that one. Longer
# than the segmenter's pause on purpose, and short enough not to feel like a
# delay before the next question.
PRACTICE_ANSWER_CONTINUATION_S = 2.5

# How long the rehearsal waits for the suggested reply before listening for an
# answer. The question travels the inbound pipeline, so the reply is written and
# read out loud while the question is still being spoken; listening straight
# after asking opened the answer window before the user had seen the reply, and
# the assistant's own voice coming back through the microphone was taken as
# their answer - which is what "the answer appears and vanishes" looked like.
PRACTICE_SUGGESTION_WAIT_S = 20.0

# How long to wait for any sign that a reply is being worked out at all. Without
# it, a rehearsal with suggestions switched off would sit through the whole wait
# above on every question, waiting for something nobody is preparing.
PRACTICE_REPLY_GRACE_S = 2.0

# The gap between a reply being published and its first block of audio reaching
# the headphones. Waited out before asking whether they are quiet, because
# silence that has not started yet reads as silence.
PRACTICE_PLAYBACK_GRACE_S = 0.5

# A voice of its own, so the question and the suggested reply are told apart by
# ear rather than by reading the screen.
AGENT_VOICE = "en_US-ryan-medium"

# Working with a text that is not part of the conversation: a passage to
# translate, or one to be summed up before talking about it. Both are pasted by
# hand and read afterwards, so nothing here is on the meeting's latency path -
# the budget is the user's patience, not two seconds.
TEXT_DESK_MODEL = TRANSLATION_MODEL

# A pasted passage is orders of magnitude longer than an utterance, and a
# translation is about as long as its original.
TEXT_DESK_MAX_TOKENS = 4096

# How much text is accepted at once. Beyond this the reply would not fit in the
# token budget anyway, and the wait stops being worth it; the extra is dropped
# rather than silently mistranslated.
TEXT_DESK_MAX_CHARS = 6000

# Whole passages, so both bounds are far above the conversational ones. The
# first bounds the gap between reads, the second the whole reply.
TEXT_DESK_TIMEOUT_S = 120.0

TEXT_DESK_DEADLINE_S = 120.0

# Whether a translated text is checked against its original before being shown.
#
# On, because of what the unchecked drafts did. Measured on a news article:
# "cooperation" came back as "международное сотрудничество" with the adjective
# invented, "early investment" as "своевременные инвестиции" - a different claim
# - "recycling systems" as "системы рециклинга" where Russian has its own words,
# and "underground water resources" promoted to the narrower "водоносные
# горизонты". Each is fluent and none is what the author wrote. Asking for
# fidelity in the prompt prevented none of it; a second pass shown the original
# and the draft together does. It costs one more request, and nothing here is on
# the meeting's latency path.
TEXT_DESK_REVIEW = True

# How long the mouse has to rest on a word before it is pronounced.
#
# Nothing is spoken while the cursor is travelling: crossing a line of text on
# the way to something else would otherwise fire a word every few pixels. Long
# enough to mean "this one", short enough not to feel like a delay - and close
# to how long a spoken word lasts, so resting on one word after another tracks
# the cursor instead of falling behind it.
WORD_HOVER_SETTLE_MS = 400

# Speech recognition. A transcript scoring below this is discarded rather than
# acted on: a quiet loopback produced "You" at 43%, and it was recorded as
# something the other participant said. Real speech in the same runs scored 62
# to 92, so the margin is real but not large - lower this if phrases you did say
# start disappearing.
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

# Voice activity detection. "auto" uses Silero when it is installed and the
# energy detector otherwise. Measured here on twelve seconds of a quiet room:
# the energy detector reported fourteen bursts of speech, Silero none, never
# exceeding a probability of 0.03. Loudness cannot tell a microphone's own hiss
# from a person, and the bursts it let through made recognition invent phrases.
VAD_ENGINE = "auto"

# Speech has to be clear to start an utterance, and only not-clearly-over to
# continue it, so a dip inside a word does not cut the phrase in half.
VAD_SPEECH_THRESHOLD = 0.5

VAD_CONTINUE_THRESHOLD = 0.35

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
