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

The assistant has three responsibilities:

1. Help the user understand the remote participant by showing a Russian translation of English speech.

2. Help the user answer, by suggesting a reply to what was asked — in English to say
   and in Russian to check — and speaking it into the headphones. The suggestion is
   built from notes the user writes about the meeting beforehand: the topic, the
   project names, the facts they expect to be asked about.

3. Help the user speak English — **off by default** — by:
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
  -> translation EN -> RU            -> Russian text on screen
  -> suggested reply (meeting notes) -> English and Russian on screen
                                     -> streaming speech synthesis (English)
                                     -> playback in the user headphones only
```

The translation and the suggestion run at the same time, not one after the
other: both start from the same recognized English and each costs the endpoint
two to three seconds, so in turn the suggestion would arrive six seconds into a
silence the user is expected to fill.

A suggestion is offered and nothing more. The user reads it, decides whether it
is true, and says it themselves. Nothing is sent to the meeting.

Not every remote turn is a question. "Right, that makes sense" gets no
suggestion, and the panel says so rather than inventing one.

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

That is not a theoretical warning. A run on this machine bound both the loopback
and the output to the room speakers, which is what the defaults pick when the
speakers come first: the phrase went out loud, the microphone heard it, and the
outbound pipeline began translating and speaking the application's own voice
back at itself within seconds. Bind both roles to the headphone endpoint.

**The microphone is off by default**, and the tick box that opens it is in the
device panel. Even through headphones it hears the user reading a suggested
answer out loud, which is then recognized, translated and spoken back at them.
Measured live, that filled the log with the user's own voice, produced invented
phrases from silence, and pushed one turn to 47 seconds.

**Automatic barge-in is off** for a related reason: the loopback captures the
very headphones the prompter plays into, so its own voice arrives as the other
participant speaking and cut phrases off after 0.4 s with nobody talking. The
"Стоп" button interrupts it instead. Both are settings — `MICROPHONE_ENABLED_BY_DEFAULT`
and `BARGE_IN_ENABLED` — not decisions baked into the code.

## Voice activity detection

Speech is found with Silero, a small neural model, not by loudness:

```bash
pip install -e ".[vad]"
```

It runs on the ONNX runtime speech recognition already installs — no torch — and
costs 0.11 ms per 32 ms block. Without it the application falls back to an energy
detector and says so; that detector is measurably not good enough.

Measured on the same signals. A quiet room, rebuilt from the one that caused the
problem (rms 0.00058 with occasional bursts):

| | quiet room | a real 2.1 s phrase |
| --- | --- | --- |
| energy | 9 bursts of "speech", 1 long enough to be recognized | 1 run, none long enough |
| Silero | none | one continuous run, 1952 ms |

Both halves matter. What the energy detector let through was handed to
recognition, which invented "Продолжение следует..." from it — confidently, with
a no-speech probability of 0.000, so no confidence threshold could have caught
it. And what it did with real speech was chop it into fragments, which only
became whole phrases because the segmenter waits 900 ms before deciding an
utterance ended.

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

Measured against the configured endpoint over repeated runs: **1.6-3.4 s per
translation, median around 3.0 s**, which puts end-to-end well above the two
second target. Three measurements say where that time is, and what is not worth
trying:

| | |
| --- | --- |
| before the first delta | 2.8 s median — **92% of the reply** |
| after the first delta | 0.24 s median, in about 4 chunks |
| with vs without conversation context | 3.10 s vs 3.04 s — no difference |
| first call of a session vs later ones | no penalty; the spread is just noise |

So the endpoint is the latency, and the application cannot move it:

- **Speaking the first sentence before the rest arrives** would save the 8% tail
  at most, and nothing at all for a one sentence prompt, which is most of them.
- **Caching the style prompt** would cache something that costs nothing; the
  context is free, and the endpoint injects ~4200 tokens of its own anyway.
- **Warming up the connection** was measured and there is nothing to warm: the
  first call is not slower than the rest.

A faster endpoint moves the number directly. Nothing else measured here does.

What the application does do is refuse to wait forever. The HTTP client timeout
bounds the gap between reads, not the length of a reply, so a stream that keeps
trickling can run indefinitely — one was measured at **32 s**. Past
`TRANSLATION_DEADLINE_S` the translation is abandoned and the recognized text is
shown instead; a prompt that late is worse than none, and the pipeline queue is
held for the whole of it.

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

A suggestion is deliberately short — two sentences at most and under forty
words. It has to be held in the head and said out loud while another person
waits, and it has to fit on screen without being scrolled. Short is not vague:
the prompt asks for the tool, the number or the thing by name. Measured on four
questions: 13 to 22 words, against 30 to 40 before.

### How fast a suggestion is

Measured against the configured endpoint on the same three questions and the
same meeting notes:

| model | median | spread |
| --- | --- | --- |
| `claude-sonnet-4.6` (default) | 4100 ms | 2847-4559 |
| `claude-haiku-4.5` | 2786 ms | 2593-3347 |

Haiku is about a third faster and its answers were grounded in the notes, but
three questions do not establish equal accuracy, and a suggestion is read out
loud as the user's own words. `ANSWER_MODEL` in `config/settings.py` switches it
for anyone who would rather have the second and a half back.

## Rehearsal

"Начать тренировку" turns the assistant into someone to practise against. The
interviewer reads the meeting notes, asks a question, listens to the answer said
out loud, and asks the next thing about what was said:

> What are you working on for your PhD research?
> — My research is about speeding up CT image reconstruction using GPUs.
> What part of the reconstruction process are you actually trying to make faster?
> — I use CUDA to accelerate the backprojection step, it is the slowest part.
> Why is backprojection so much slower than the other steps?

The questions arrive where the other participant's do, so the translation, the
suggested reply and the log all work exactly as in a meeting.

Two things differ from a meeting, and both follow from what is being practised —
answering in English:

- the microphone opens for the rehearsal and closes again when it ends;
- the answer is recognized as English, and the meeting's own outbound pipeline
  stands down for the duration rather than translating it from Russian.

The interviewer has a voice of its own (`AGENT_VOICE`), downloaded on first use,
so a question and the reply suggested for it are told apart by ear. The
microphone is muted while it speaks — otherwise it records the question as the
answer to it.

Nothing is asked of the user until they have been given the reply. The question
travels the inbound pipeline, so the suggested answer is written and read out
loud while the question itself is still being spoken — and a rehearsal that
started listening straight after asking could have the turn over before the user
had read anything. What ended it was usually the assistant's own voice: the
prompter plays into the same headphones the microphone sits beside, so its reply
came back as an answer to a question nobody had seen yet, and the next question
followed at once. That is what "the answer appears and vanishes" was.

So the rehearsal now waits for the reply to be offered and for the headphones to
fall silent before the answer window opens, ignores anything heard while the
prompter is speaking, and does not end a turn on speech that came back as
nothing recognizable — a cough is not an answer. A rehearsal with suggestions
switched off is not delayed by any of this: no reply is being prepared, and
`PRACTICE_REPLY_GRACE_S` is how long it takes to notice.

An answer is finished when the person stops talking, not when they pause. The
segmenter ends an utterance after `VAD_SILENCE_TO_END_MS`, which is right for a
phrase said in a meeting and wrong for an answer being thought through: one
answer arrived as two, the first half was taken as the answer, and the second
arrived while the next question was being asked and was recorded as the answer
to that one. The rehearsal therefore keeps listening for
`PRACTICE_ANSWER_CONTINUATION_S` after each fragment, and joins what it hears
into one answer.

## Working with a text

Two buttons next to "Завершить", one window each. Neither is about the
conversation: they are for a text that turns up during one — an abstract, a
paragraph of a paper, a message — which has to be understood before it can be
talked about. A window each rather than two columns in one, because the two jobs
are wanted at different moments and rarely together. Neither window is modal, so
the meeting behind them carries on being translated, and what was pasted stays
in a window when it is closed.

**Перевод текста** translates the whole of it in the academic style, without
summarizing or omitting anything. Nothing is chosen: the direction is read from
the text, Russian into English and English into Russian, and the window says
which way it went. It counts words rather than letters — a Russian paragraph
about Computer Science has more Latin letters in it than Cyrillic ones, and is
still Russian.

The draft is then checked against the original before it is shown, in a second
call that is given both texts together. The reason is what the unchecked drafts
did, measured on a news article: `cooperation` came back as "международное
сотрудничество" with the adjective invented, `early investment` as "своевременные
инвестиции" — investment made in good time is not investment made early —
`recycling systems` as "системы рециклинга" where Russian has its own words, and
`underground water resources` promoted to the narrower "водоносные горизонты".
Every one of them is fluent, and none of them is what the author wrote.

Asking for fidelity in the prompt did not prevent any of it, and could not: the
first pass is writing prose, and a word that improves the sentence reads as
belonging in it. Shown the original and the draft side by side, the same model
finds them. It costs one more request, which nothing on this path is in a hurry
for; `TEXT_DESK_REVIEW` switches it off. A check that fails leaves the draft
standing — an unchecked translation beats an empty field.

**Разбор текста** says what questions the text deals with and what its author
argues, in English at B1. Two things about the shape of that answer follow from
what is done with it — it is read out loud to somebody who has not seen the
text. It is connected prose rather than a list, because a list read out loud
sounds like a list being read out loud, and it is 120 to 180 words, which is
under a minute of speaking. B1 is the point rather than a limitation: the
sentence has to be sayable without stumbling and understood the first time. The
terminology of the text is kept — it is what the conversation will be about —
and everything around it is plain.

Point at a word in the answer and it is pronounced into the headphones, in the
prompter's voice and at its tempo. A word rather than the whole paragraph,
because the paragraph is something the user can read: what they cannot do is say
one particular word in it. Pointing is the smallest way to ask, and asking again
costs nothing — which is what practising a word is.

Nothing is spoken while the cursor is travelling. It has to rest on a word for
`WORD_HOVER_SETTLE_MS` first, or crossing a line on the way somewhere else would
fire a word every few pixels; and a word already spoken is not spoken again
until the cursor has been elsewhere. A point below the text or past the end of a
line is not a word at all — Qt maps such a point onto the nearest character,
which would otherwise pronounce the end of the paragraph at anyone hovering near
it. Neither is punctuation: a voice reading a full stop out loud teaches nobody
anything. The tick box above the field switches the whole thing off.

It is the meeting's own prompter that speaks, which is what makes the tempo and
the gate over the inbound pipeline work here for free — a word read out loud is
not the other participant speaking. The translation column has no such offer: a
translation is quoted or read off the screen, not said.

Both go to the same endpoint as everything else, with a budget of their own: a
pasted passage is orders of magnitude longer than an utterance, so
`TEXT_DESK_MAX_TOKENS` and `TEXT_DESK_DEADLINE_S` are measured in whole texts and
minutes. Neither is on the meeting's latency path, and each runs as its own task:
one column waiting never stops the other, or the conversation.

Without a configured key the window still opens and says it cannot work.
A translation of a paper is not something to offer a placeholder for.

## Where things are on screen

Three columns. The answer holds the middle one over the full height of the
window, because it is the only thing on screen that is read while somebody is
waiting, and it is read out loud rather than glanced at. Both flanks are set to
the same width and keep it — every pixel a wider window brings goes to the
middle — so the phrase to be said sits in the centre of the screen and the eyes
do not travel to a corner for every reply. Inside the panel the answer is
centred both ways for the same reason.

What was said and the log are on the left, the notes, the rehearsal and the
devices on the right.

Answers are kept rather than replaced. The next suggestion can arrive for
anything — the other participant clearing their throat, a stray remark the
microphone caught, the assistant hearing itself — and the answer the user was
about to say would otherwise be gone at the moment they most need it. The two
arrows under the text walk back through everything that has been offered,
including phrases of the user's own that were translated for them to say. New
answers keep arriving while an old one is being read: they are added and
counted, and the position line says there is something newer, but nothing moves
under the user's eyes until they ask for it. While an older answer is on screen
the voice leaves it alone — what is being spoken and highlighted is always the
newest one.

"Мой текст" opens a window for something prepared beforehand and read out during
the meeting: an opening, a description of the work, an answer written in
advance. Nothing is done to it — it is not translated, analysed or sent
anywhere. It is held in a centred column of a width the eye takes in without
moving the head, in larger type, and it scrolls, because a prepared text is
longer than a screen and the part being read has to be brought to the middle
rather than hunted for at the bottom.

A running line, as a news reader has, was considered instead and rejected. A
suggested answer is two sentences and under forty words by design, so it fits on
screen with nothing to scroll, and a moving line would fight the karaoke
highlight — which already leads the eye through the phrase, in the tempo of the
voice, without moving anything.

## Not on the shared screen

"Скрыть от демонстрации экрана", on by default, keeps the application out of a
shared screen. The windows stay on the physical display, exactly as before; what
disappears is their place in a Telemost screen share, a screenshot and a
recording, and the button on the taskbar.

The reason is what the other participant would otherwise be shown. The user
shares their screen for a slide or an editor, and next to it is a panel of
subtitles of the other participant's own speech, a suggested answer being
written, and a log of the conversation they are having. It is a distraction the
user cannot move out of the way, because they are reading it.

Two things give the application away, and they need two unrelated mechanisms.

The windows are hidden with Windows' own `SetWindowDisplayAffinity` and
`WDA_EXCLUDEFROMCAPTURE`, the mechanism a password manager uses to keep a vault
off a shared screen. Verified here: a window reports affinity `0x11` after the
call and keeps it across being closed and opened again — which the two text
windows do constantly.

The taskbar button is a separate matter, because the taskbar is a window of its
own and is captured as part of the desktop with the button on it. It is removed
with `ITaskbarList::DeleteTab`, which changes nothing else about the window —
where the `WS_EX_TOOLWINDOW` style, the usual shortcut, would also rebuild the
frame without the minimize and maximize buttons and drop the window out of
Alt+Tab. Alt+Tab therefore still reaches the assistant while its button is gone,
which is how the user gets back to it.

### Getting the window back

`Ctrl+Alt+A` (`SHOW_WINDOW_HOTKEY`) brings the window to the front from
wherever the user is, and sends it away again when it is already there. One key
for both directions is one thing to remember while somebody is talking.

Alt+Tab still works — the taskbar call changes no window style, so the assistant
stays in the switcher, minimized or not, and that was measured rather than
assumed. The hotkey exists because the task switcher is itself part of a shared
screen: holding Alt+Tab puts a panel with the application's name in front of the
other participant, and a registered hotkey puts nothing on the screen at all.

Windows hands the press straight to this process, so no other program sees it
while the assistant runs — which is also why the combination is given back when
the window closes, and why one that is already taken is reported in the status
bar at start-up instead of failing silently.

One implementation note, because it cost a debugging session and is invisible in
the code: the filter that watches for the press must not be the same object as
the `QObject` that owns it. Measured here — a class inheriting both `QObject` and
`QAbstractNativeEventFilter` was never called by PySide6, receiving no messages
at all, where a plain filter received every message the application got.

`WDA_MONITOR`, the older capture flag, is deliberately not used as a fallback.
It hides the contents by painting the window black in the capture, and a black
rectangle following the user around a shared screen is more distracting than the
window it replaces.

What it does not cover: the capture flag needs Windows 10 version 2004 or newer,
and where it is missing the switch is disabled and says so rather than
pretending. Menus, combo box drop-downs and tooltips are separate windows of
their own and are not marked, so one can appear in a share for as long as it is
open. And nothing here hides anything from a camera pointed at the screen.

The switch is a switch, not a rule: showing the panel on purpose stays one click
away.

## The conversation

Every turn of both speakers is recorded, including one whose translation failed —
the original text is kept and the file says the translation was unavailable, so a
degraded meeting still exports in full.

The button above the log switches between what was said and what was suggested
in reply — after a meeting the useful record is often the answer rather than the
question. The file carries both.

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

## Building it

```bash
pip install -e ".[build]"
python packaging/build.py
```

That produces `dist/TranslatorAssistant/`, with `TranslatorAssistant.exe` inside
it. The whole folder is the application; the executable on its own will not run.
Built here: 368 MB, about three minutes.

`python packaging/build.py --gpu` bundles the CUDA runtime as well, which is
what lets Whisper use an NVIDIA card — `large-v3-turbo` at 21.7% word error
against `base`'s 31.6% on the CPU. It is a choice rather than the default
because cuBLAS and cuDNN together are several times the size of everything else
in the build, and a machine without an NVIDIA card gains nothing by carrying
them. Without them the application falls back to the CPU by itself, exactly as
it does from source.

A one-folder build rather than a single file: the application loads a model, a
voice and CUDA libraries by path at runtime, and a single-file build unpacks
itself into a temporary directory on every start — which moves those paths,
costs seconds before the window appears, and puts the downloaded models
somewhere that is deleted afterwards.

Three things are deliberately left out of it.

**The `.env` file**, because it holds the API key and the folder is something
that gets copied around. Put it next to `TranslatorAssistant.exe` by hand, once.
In a build every path the application uses — the key, the models, the logs, the
exported conversations — is measured from the executable's own directory rather
than from a source tree that is no longer there.

Without it the application still starts and still recognizes speech, but the
meeting is not translated: translation falls back to the mock provider, whose
output is the original text with a marker in front of it, and nothing is
suggested, rehearsed or worked on. That used to be a line in the log, which is
not where anyone is looking. It is now the first thing in the status bar, it
names the file and the folder to put it in, and it stays there until something
replaces it.

**The models.** The Whisper model and the voices are hundreds of megabytes and
are downloaded on first use either way. The first start is therefore slow and
needs a network; every start after it is not.

**What was said in a meeting.**

Three things had to be added to the build that running from source gets for
free, and all three were found by running the executable and reading its log
rather than by reasoning about it.

The Silero model is a file inside its package rather than an import, and without
it the application had fallen back to the energy detector — the one that reports
a quiet room as speech.

The pronunciation rules Piper turns text into phonemes with are read by a native
module, and a native module does not raise a Python exception when its data is
missing: it takes the process with it. The first build reached "Loading Piper
voice" and the window vanished, with nothing after that line in the log.

And the CUDA libraries are found through the installed packages when running
from source, which do not exist in a build; `services/stt/model_pool.py` looks
beside the interpreter instead.

One more thing the build made visible, in the application rather than in the
packaging. A voice is two files, and a download interrupted between them — by
closing the window during a first start, which is exactly when it happens —
left one. Judging the voice present by its model alone made that state
permanent: every later start found the `.onnx`, decided the voice was there, and
failed on the `.json` that nothing would ever fetch again. Half a voice is now
thrown away and downloaded again.

## Documents

- `TESTING.md` — как проверить приложение живым голосом
- `ARCHITECTURE.md` — architectural rules
- `STYLE.md` — translation style
- `ROADMAP.md` — development phases
- `TASKS.md` — current tasks
