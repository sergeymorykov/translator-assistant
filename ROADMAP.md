# Development Roadmap

## Phase 1

Core

- EventBus
- Domain events
- Data models
- Logging
- Settings
- Provider protocols and mock providers
- ConversationMemory
- LatencyMonitor
- PipelineController
- UI (PySide6 + qasync)

---------------------

## Phase 2

Audio Capture

- Device enumeration for the three roles
- Microphone capture (OUTBOUND)
- WASAPI loopback capture (INBOUND)
- Monitor output playback (headphones only)
- Voice activity detection

---------------------

## Phase 3

Streaming Whisper

- faster-whisper provider
- Two independent instances (ru and en)
- Partial and final transcripts with confidence

---------------------

## Phase 4

Translation Engine

- Claude provider with streaming
- Academic Student style only
- Conversation context passed to the model

---------------------

## Phase 5

Speaking Assistant

- Streaming English TTS (Piper / Edge)
- Adjustable speed
- Repeat
- Karaoke highlighting
- Headphone playback only
- Barge-in and manual stop

---------------------

## Phase 6

Conversation Manager

- Full orchestration of both pipelines
- Degradation policies in real conditions
- Conversation log and export

---------------------

## Phase 7

Performance

- Latency budget tuning
- Model warm-up
- Queue and buffer tuning

---------------------

## Phase 8

Packaging
