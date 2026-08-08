# AI Meeting Interpreter

## Goal

Desktop application that helps a Russian-speaking student communicate with an English-speaking person during online meetings.

Target meeting platform:
- Yandex Telemost

Primary language:
- Russian

Target language:
- English

Target user:
- Computer Science student.

The application must prioritize:
- low latency
- natural communication
- reliability
- modular architecture

## Primary Goal

The application is **not** a machine translator.

It is a real-time meeting assistant for a Russian-speaking Computer Science student communicating with an English-speaking person.

The assistant has two equally important responsibilities:

1. Help the user understand the remote participant by showing a Russian translation of English speech.

2. Help the user speak English by:
   - translating Russian speech into natural academic English,
   - displaying the English sentence,
   - synthesizing high-quality English speech,
   - playing it only in the user's headphones,
   - allowing the user to repeat it aloud.

The synthesized English speech is intended for the user only and is never automatically transmitted to the meeting.

## Two independent pipelines

Those two responsibilities are implemented as two pipelines running at the same time.

### INBOUND — understand the other person

```
Yandex Telemost
  -> system audio capture (WASAPI loopback)
  -> voice activity detection
  -> speech recognition (English)
  -> translation EN -> RU
  -> Russian text on screen
```

This pipeline never synthesizes speech.

### OUTBOUND — help the user speak (voice prompter)

```
User microphone
  -> voice activity detection
  -> speech recognition (Russian)
  -> translation RU -> EN
  -> English text on screen
  -> streaming speech synthesis (English)
  -> playback in the user headphones only
```

The synthesized English speech is a voice prompter.

The user hears the correct pronunciation and repeats the phrase out loud.

**The synthesized speech is never sent to the other person.**

There is no virtual microphone and no audio route towards the meeting.

The two pipelines are independent.

A failure in one pipeline never stops the other one.

If the remote participant starts speaking while the prompter is playing, playback is interrupted immediately (barge-in).

**Headphones are required.** The prompter is captured by the same loopback that records the
meeting, so the inbound pipeline is muted while it speaks. Through open speakers the prompter
would also reach the microphone and the application would start translating its own voice.

## Translation style

The application supports exactly one style: Academic Student.

Business, casual and other styles are not supported and are not planned.

See `STYLE.md` and `config/prompts.py`.

## Documents

- `ARCHITECTURE.md` — architectural rules
- `STYLE.md` — translation style
- `ROADMAP.md` — development phases
- `TASKS.md` — current tasks
