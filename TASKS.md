# Tasks

## Phase 1 — Core

### Step 1.1 — Documentation and contracts

- [x] Document the two pipeline model in `README.md`
- [x] Document architectural rules in `ARCHITECTURE.md`
- [x] Update `ROADMAP.md`
- [x] Project metadata and tooling (`pyproject.toml`)
- [x] Data models (`core/models`)
- [x] Domain events (`core/events`)
- [x] EventBus (`core/event_bus.py`)
- [x] Logging (`core/logging_setup.py`)
- [x] Settings (`config/settings.py`)
- [x] Provider protocols and mock providers (`services/stt`, `services/translation`, `services/tts`)
- [x] ConversationMemory (`services/conversation`)
- [x] LatencyMonitor (`services/latency`)
- [x] PipelineController and policies (`pipeline`)
- [x] Tests for everything above

### Step 1.2 — UI

- [x] Application assembly (`app/composition.py`)
- [x] Scripted input, so both pipelines can be driven without a microphone
- [x] Bus to Qt bridge (`ui/event_bridge.py`)
- [x] Application entry point `main.py` with qasync event loop
- [x] Main window: remote Russian text panel
- [x] Main window: local English prompt panel with confidence indicator
- [x] Conversation log panel fed by `ConversationMemory`
- [x] Latency indicator fed by `LatencyMonitor`
- [x] Device selection for the three audio roles
- [x] Prompter toggle, replay and stop controls
- [x] Run the whole application on mock providers

## Phase 2 — Audio

- [x] Audio backend protocol and `soundcard` implementation
- [x] Conversion between `AudioFrame` and numpy
- [x] Device enumeration for the three roles
- [x] Microphone capture (outbound)
- [x] WASAPI loopback capture (inbound)
- [x] Monitor output playback (headphones only)
- [x] Adaptive voice activity detection
- [x] Utterance segmentation with pre-roll and pause tolerance
- [x] Echo gate: the prompter must not be heard as the other person
- [ ] Re-enumerate devices while running (hot plug)
- [ ] Acoustic echo cancellation, so the meeting stays transcribed while the prompter speaks

## Phase 3 — STT

- [x] faster-whisper provider, transcription off the event loop
- [x] One shared multilingual model instead of two instances
- [x] Lazy loading with a warm-up that also proves the device works
- [x] Automatic fallback from GPU to CPU
- [x] Confidence from `avg_logprob` and `no_speech_prob`
- [x] Scripted wrapper, so typed input uses the same code path as speech
- [x] Latency measured from the end of speech, not from its start
- [x] GPU support: pip-installed CUDA libraries registered for DLL search on Windows
- [x] Model chosen by device (`large-v3-turbo` on GPU, `base` on CPU)
- [x] VAD pause widened to 900 ms, so a phrase is not split mid-term
- [ ] Re-recognize a phrase on demand when confidence is low
- [ ] Prompt Whisper with the conversation context to improve terminology
- [ ] Make VAD sensitivity adjustable: a noisy room currently produces
      utterances from background sound

## Phase 4 — Translation

- [x] Claude streaming provider
- [x] Conversation context in the prompt
- [x] Credentials from the environment, never from the repository
- [x] Replies that are not translations are rejected, so degraded mode shows the original
- [x] Falls back to the mock provider when no key is configured
- [ ] Reduce translation latency — the configured endpoint adds ~3 s per call
- [ ] Prompt caching once the style prompt exceeds the endpoint's cacheable minimum

## Phase 5 — Prompter

- [x] Piper provider, local and streaming
- [x] Edge provider, with streaming MP3 decoding
- [x] Engine chosen automatically: local, then online, then the tone
- [x] Engine PCM resampled and re-cut into playback blocks without seams
- [x] Both engines honour the requested tempo
- [x] Measured on the real engine: 0.25 s per four second phrase, 17x realtime
- [x] Speed control in the interface, carried into the synthesis call
- [x] The applied tempo is published, so the slider shows what will be heard
- [x] A new tempo never interrupts the phrase already being heard
- [x] Karaoke highlighting, on the clock of the audio rather than of synthesis
- [x] Word timings from the online engine, which reports them exactly
- [x] Playback ends when the sound does, not when synthesis does, so barge-in
      works for the whole phrase and an interrupted one reports what was heard
- [x] The latency budget measures waiting, not listening to the prompt
- [ ] Measure the online engine the same way
- [ ] Remember the tempo between sessions

## Phase 6 — Conversation Manager

- [x] The conversation is recorded as data, not as items in a list widget
- [x] The record and the translator's context window are separate lengths
- [x] Turns are ordered by when they were said, not by when their translation
      came back — the pipelines run at different speeds and interleave
- [x] Export to Markdown, with times relative to the start of the meeting
- [x] The translation client is built at start-up: importing it takes 2.3 s of
      uninterruptible work, which used to freeze the interface on the first phrase
- [ ] Choose where an export goes, instead of always the same directory
- [ ] Recognized text of a turn that was never translated is not recorded

## Phase 7 — Performance

- [ ] Latency budget tuning
- [ ] Model warm-up

## Phase 8 — Packaging

- [ ] Windows build
