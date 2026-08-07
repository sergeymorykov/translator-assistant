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

- [ ] Application entry point `main.py` with qasync event loop
- [ ] Main window: remote Russian text panel
- [ ] Main window: local English prompt panel with confidence indicator
- [ ] Conversation log panel fed by `ConversationMemory`
- [ ] Latency indicator fed by `LatencyMonitor`
- [ ] Device selection for the three audio roles
- [ ] Prompter toggle, replay and stop controls
- [ ] Run the whole application on mock providers

## Phase 2 — Audio

- [ ] Device enumeration
- [ ] Microphone capture
- [ ] WASAPI loopback capture
- [ ] Monitor output playback
- [ ] Voice activity detection

## Phase 3 — STT

- [ ] faster-whisper provider
- [ ] Two independent instances
- [ ] Confidence extraction

## Phase 4 — Translation

- [ ] Claude streaming provider
- [ ] Conversation context in the prompt

## Phase 5 — Prompter

- [ ] Piper provider
- [ ] Edge provider
- [ ] Adjustable speed
- [ ] Karaoke highlighting

## Phase 6 — Conversation Manager

- [ ] Real condition orchestration
- [ ] Conversation export

## Phase 7 — Performance

- [ ] Latency budget tuning
- [ ] Model warm-up

## Phase 8 — Packaging

- [ ] Windows build
