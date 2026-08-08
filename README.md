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

## Speech recognition

Recognition runs locally with faster-whisper. The model is downloaded on first run.

Measured on this machine (RTX 3060 Laptop, 6 GB) with noisy synthesized speech
containing technical terms:

| model | mean WER | GPU speed | VRAM | CPU speed |
| --- | --- | --- | --- | --- |
| base | 31.6% | 60x realtime | 347 MiB | 5.6x |
| small | 32.2% | 30x | 763 MiB | 1.9x |
| medium | 28.9% | 18x | 2107 MiB | — |
| large-v3-turbo | 21.7% | 26x | 2235 MiB | — |

`WHISPER_MODEL_SIZE = "auto"` picks `large-v3-turbo` on a GPU and `base` on a
CPU. On a GPU every model is far inside the latency budget, so the choice is
about accuracy, and the smaller ones make mistakes that change meaning: they
transcribed "асинхронный" as "синхронный", which would travel into the
translation unnoticed. On a CPU the ranking inverts - anything above `base`
spends the whole budget.

Set the constant in `config/settings.py` to pin one model.

The GPU is used automatically when the CUDA runtime libraries are installed:

```bash
pip install -e ".[gpu]"
```

Without them the application falls back to the CPU on its own.

End to end, measured through loopback with the whole application running:
1.65 s on the GPU with `large-v3-turbo`, 1.71 s on the CPU with `base`.

Most of that is the pause the application waits out before deciding an
utterance has ended (`VAD_SILENCE_TO_END_MS`, 900 ms). Recognition itself takes
0.28-0.62 s. The pause is deliberately generous: at 700 ms the segmenter split
"computer science" across two utterances.

## Translation

Translation runs through an Anthropic-compatible endpoint. Configure it with a
`.env` file in the project root (copy `.env.example`); the file is git-ignored
and the key is never read from anywhere else.

```
TRANSLATOR_API_BASE_URL=https://api.anthropic.com
TRANSLATOR_API_KEY=...
```

Without a key the application still runs — translation falls back to the
deterministic mock provider, which is also what the tests use.

The model is `TRANSLATION_MODEL` in `config/settings.py`. Note that a proxy
endpoint may use its own model IDs (`claude-sonnet-4.6` rather than
`claude-sonnet-4-6`) and may inject a system prompt of its own; a reply that
answers as an assistant instead of translating is rejected, and the pipeline
shows the recognized text unchanged rather than putting nonsense on screen.

### Latency

Measured against the configured endpoint: **2.2-4.4 s per translation, median
3.0 s**, which puts end-to-end at roughly 3.6 s and above the two-second target.
Most of that is the endpoint, not the model — it also adds ~4200 tokens of its
own system prompt to every request, and buffers the stream, so streaming
delivers the text in about three chunks rather than continuously.

Nothing in the application caps this. A faster endpoint moves the number
directly.

## Speech synthesis

The prompter speaks through one of two engines, both streaming, both playing
into the headphones only.

| engine | where it runs | install |
| --- | --- | --- |
| Piper | locally, on the CPU | `pip install -e ".[piper]"` |
| Edge | Microsoft's online voices | `pip install -e ".[edge]"` |

`TTS_ENGINE = "auto"` prefers Piper, falls back to Edge, and finally to the mock
tone. Piper is preferred because it is local: the translation endpoint already
spends the whole latency budget, and an online voice adds a network round trip
on top of it. Edge sounds better, and is worth choosing on a fast connection.

Without either package the application still runs — the English text appears as
usual and the prompter plays a tone instead of speaking.

The Piper voice (`PIPER_VOICE` in `config/settings.py`) is downloaded into
`models/piper/` on first use. If the download fails, the message names the
command to run by hand.

Engines have their own sample rate and their own idea of a block: Piper hands
over a whole sentence at 22.05 kHz, Edge sends MP3 at 24 kHz. Both are
resampled to the project rate and re-cut into 40 ms blocks
(`services/tts/framing.py`), so playback starts on the first block rather than
after the phrase, and a barge-in falls silent within one block.

### Tempo

The slider in the prompter panel sets how fast the voice speaks, between 0.5x
and 1.5x. Piper scales phoneme durations, Edge takes a percentage; neither is an
exact multiplier, because pauses do not stretch with the words. Measured on the
same phrase: 4.2 s at 1.00x, 7.2 s at 0.50x, 3.1 s at 1.50x.

A new tempo applies to the next phrase, and to a replay of the current one — it
never interrupts a phrase the user is already listening to. The value is clamped
before it reaches a voice, and the interface shows the tempo that was applied
rather than the one that was asked for.

### Karaoke

The word being pronounced is highlighted in the prompt, so the user can follow
the voice while reading it out loud.

Edge reports word timings itself and they are used as they arrive. Piper does
not: it reports phoneme alignments, and espeak merges neighbouring short words
into one phonetic group, so a phrase of ten words comes back as nine groups and
everything after the merge would highlight the wrong word. Its words are instead
spread over the duration it actually produced, in proportion to their length.

Measured through the application on an eleven word prompt: every word announced
within 6 ms of its place in the audio. That is the schedule against the audio
timeline; the delay of the sound card itself is not included.

### When a phrase is over

The prompter is audible for as long as the sound lasts, not for as long as the
voice takes to generate it — the local engine produces a four second phrase in a
quarter of a second. Barge-in, the replay, the interrupted-phrase report and the
highlight all read the same clock (`pipeline/playback_clock.py`).

Measured with Piper: a 4.7 s prompt interrupted 1.5 s in reports 1.51 s heard,
and the latency figure stays at the moment the voice began rather than swallowing
the seconds spent listening.

### Latency

Measured here on the CPU with `en_US-lessac-medium`, driving the whole
application: **0.25 s to speak a four second phrase**, about 17x realtime. The
voice loads and warms up once at start-up, which takes a few seconds and happens
behind the already usable interface.

Piper generates a sentence per pass, so the first block reaches the headphones
when the first sentence is ready — after 145 ms of 254 ms for a two sentence
prompt, and only at the end of the 248 ms for a one sentence one. Either way the
prompter is a rounding error next to the 1.9-5.8 s the translation endpoint
spent in the same run.

## The conversation

Every turn of both speakers is recorded, including one whose translation failed —
the original text is kept and the file says the translation was unavailable, so a
degraded meeting still exports in full.

"Сохранить" in the log panel writes it to `conversations/` as Markdown, named so
the files sort by date, and the panel says where it went. The button next to it
opens a save dialog instead; it is separate because a modal dialog in the middle
of a meeting is what the plain button exists to avoid. The default directory is
git-ignored: it is what was said in a meeting.

Times in the file are offsets from the first turn, because events are stamped
with a monotonic clock that has no calendar origin — and "seven minutes in" is
what a transcript wants anyway.

The record is not the same thing as the context window the translator is shown.
The window is `CONVERSATION_CONTEXT_SIZE` turns, kept short because a long
history costs tokens and dilutes the phrase being translated; the record is the
whole meeting.

Turns are ordered by when they were said. The two pipelines run at different
speeds — an outbound turn only finishes once its prompt has been spoken — so
recording them as their translations arrive would group all of one speaker's
turns before the other's.

## Documents

- `ARCHITECTURE.md` — architectural rules
- `STYLE.md` — translation style
- `ROADMAP.md` — development phases
- `TASKS.md` — current tasks
