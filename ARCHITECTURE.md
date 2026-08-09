# Architecture

## Core principles

The application is event-driven.

Every module has exactly one responsibility.

Communication is performed only through EventBus.

UI never contains business logic.

No global variables.

Every service is replaceable.

Every module must be independently testable.

**Every module must fail independently.**

Streaming is preferred everywhere.

Audio processing never blocks UI.

Every public function has type hints.

Maximum file length:
300 lines.

Maximum function length:
40 lines.

Target latency:
less than two seconds.

## Two independent pipelines

`PipelineId.INBOUND` — understand the remote participant, and answer them:

```
system loopback -> VAD -> STT (en) ┬-> translation EN->RU -> Russian text
                                   └-> suggested reply    -> English and Russian text
                                                          -> streaming TTS (en) -> headphones
```

The two branches run concurrently. They are independent - both start from the
recognized English - and each costs the endpoint seconds, so running them in
turn would double the wait for a suggestion the user needs immediately.

A suggested reply is content the application produced, not a translation of
something a person said. It is therefore always offered and never sent: it is
shown in both languages so the user can judge it, and spoken only into their
headphones. The prompter that speaks it is the outbound one, because the words
are what the user is about to say.

`PipelineId.OUTBOUND` — voice prompter for the user:

```
microphone -> VAD -> STT (ru) -> translation RU->EN -> English text
                                                    -> streaming TTS (en) -> headphones
```

Both pipelines share one set of event types, distinguished by the `pipeline` field of every event.

Subscribers filter by pipeline at subscription time.

The pipelines are independent: a failure in one never stops the other.

## Audio routing

Audio devices have exactly three roles:

- `MICROPHONE` — the user voice, feeds OUTBOUND
- `SYSTEM_LOOPBACK` — the meeting audio, feeds INBOUND
- `MONITOR_OUTPUT` — the user headphones, the only playback target

There is no virtual microphone role.

Synthesized speech is never routed towards the meeting.

This is enforced by the type system: `PrompterPlaybackRequested` accepts `MONITOR_OUTPUT` only.

## Speech synthesis is always streaming

TTS providers must emit audio chunks while generating.

Playback must start after the first chunk, never after the whole phrase.

A provider that returns a complete audio file is incompatible with this architecture.

Reason: full-phrase synthesis consumes the entire two second latency budget.

The granularity a provider can promise is its own. Piper generates one sentence
per forward pass, so its first block arrives when the first sentence is ready,
not before: measured here, a two sentence prompt started playing after 145 ms of
254 ms of synthesis, and a one sentence prompt after all 248 ms of it. That is
inside the budget because the whole phrase costs a quarter of a second, but it
is a property of the engine, not a guarantee of the architecture.

## The highlight runs on the clock of the audio

The word being pronounced is highlighted so the user can read along.

Synthesis finishes long before the phrase is heard, so word timings cannot be
announced as they are produced. `pipeline/karaoke.py` holds them and releases
each one against a clock started by the first block of audio.

The scheduler therefore outlives the synthesis task that fed it. Synthesis
ending is not the phrase ending; only a barge-in, a stop or the next phrase ends
it.

Timings come from the engine when the engine measures words, and from the
measured duration of the phrase shared out by word length when it does not. A
highlight that drifts is a worse reading aid than an exact one; a highlight on
the wrong word is not a reading aid at all.

## Barge-in is mandatory

If the remote participant starts speaking while the prompter is playing, playback stops immediately.

Barge-in is a required behaviour, not a future improvement.

Playing is measured in real time, not in blocks generated. The local voice
produces four seconds of audio in a quarter of a second, so treating the end of
synthesis as the end of playback leaves barge-in with nothing to interrupt for
most of every phrase. `pipeline/playback_clock.py` is the one answer to "is the
prompter still speaking", and it is also what an interrupted phrase reports:
what the user heard, not what the voice managed to generate.

## The prompter must not hear itself

Loopback capture takes the whole mix of an output device, and the prompter plays into that same
device, so every synthesized phrase comes back into the inbound pipeline.

Without protection this produces two faults: the prompter interrupts itself through barge-in, and
its own words are recorded as something the other person said.

Therefore the inbound pipeline is muted while the prompter is audible, plus a short tail because
loopback lags behind playback (`audio/playback_gate.py`).

The outbound pipeline is never muted: the user speaking over their own prompt is the whole point.

Consequence: while the prompter speaks, the other participant is not transcribed. Phrases are
short, so the gap is short. Removing it needs either acoustic echo cancellation or per-process
loopback capture.

The user is assumed to wear headphones. Through open speakers the prompter also reaches the
microphone, and the outbound pipeline would translate the application's own voice.

## Suggestions are grounded, never invented

The model is given the meeting notes and the conversation so far, and told to
answer only from them and to say plainly when they do not contain the answer.

The reason is what the user does with a suggestion: they read it out loud as
their own words. A fluent invention is worse than no suggestion at all, because
it is the one failure they cannot catch by listening.

Both languages come back from a single call. Generating the English and then
translating it would be a second round trip, and the answer would arrive after
the question had already been answered by the silence.

## Conversation context

Translation is never performed on an isolated phrase.

`ConversationMemory` keeps the last N turns of both speakers and publishes the current context window.

Without preceding context an LLM cannot resolve pronouns, abbreviations and terminology.

It owns two views of the same conversation: the window, deliberately short
because a long history costs tokens and dilutes the phrase being translated, and
the whole record, which is what the log shows and an export writes out. One owner
keeps them from disagreeing.

Both are ordered by when a turn was said, not by when its translation came back.
The pipelines are independent and run at different speeds - an outbound turn is
not finished until its prompt has been spoken - so arrival order interleaves a
conversation wrongly and hands the model a reply before its question.

## Separation of responsibilities

`EventBus` only delivers events. It contains no business logic.

`PipelineController` owns the lifecycle of both pipelines:
start, stop, cancel, replay, barge-in, state transitions, queue management, degradation rules.

Decision rules are pure modules without subscriptions
(`pipeline/barge_in.py`, `pipeline/degradation.py`, `pipeline/state.py`);
only the controller subscribes and publishes.

## Provider based external services

Business logic never imports a concrete AI vendor.

STT, translation and TTS are used through protocols only.

Replacing an engine means adding one provider file and changing nothing else.

All provider methods are asynchronous and streaming.

## Graceful degradation

| Failing service | Application behaviour |
| --- | --- |
| Translation | the original recognized text is shown, the pipeline keeps running |
| TTS | the English text is shown, the prompter is marked unavailable |
| Playback | playback is cancelled, both pipelines keep running |
| STT of one pipeline | the other pipeline keeps working fully |

An exception inside a subscriber is logged and published as `ErrorOccurred`.

It never kills the bus worker and never affects other subscribers.

## Latency

Every event carries `correlation_id` and `created_at` based on `time.perf_counter()`.

`LatencyMonitor` measures every stage and the end to end time, and reports budget violations.

End to end is the wait, which ends when the user has the result: the translation
on screen and, when the prompter speaks, the voice starting. An utterance stays
open for the seconds its prompt is being listened to, and counting that as
latency would report every spoken prompt as a violation.
