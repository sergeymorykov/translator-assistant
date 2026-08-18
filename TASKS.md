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
- [x] Verified on real hardware: enumeration, loopback capture, both capture
      threads and prompter playback all come up against a Realtek endpoint
- [x] Choosing a device in the interface reopens the stream. It used to be
      remembered and ignored, so the roles kept whatever the defaults picked —
      the room speakers here, which is what made the prompter talk to itself
- [x] The prompter is heard in both ears. A mono block handed to a stereo device
      filled the first channel and left the other silent
- [x] The gate holds for the whole phrase, not until synthesis ends. Timing
      playback by the sound made those two moments seconds apart, and the
      "safety net" that reopened on synthesis put the prompter's own words into
      the conversation as the other participant's questions
- [x] The playback queue is sized by time, not by blocks. At 256 blocks it held
      ten seconds, and a thirteen second suggested answer lost its tail: dozens
      of blocks dropped and the prompter stopped mid-sentence
- [x] An apostrophe survives the end of playback. Qt decides between markup and
      plain text by looking for tags, so an escaped phrase with nothing
      highlighted showed "I&#x27;m" instead of "I'm"
- [x] A transcript scoring below `MIN_TRANSCRIPT_CONFIDENCE` is discarded. A
      quiet loopback produced "You" at 43% and it was recorded as the other
      participant; real speech in the same runs scored 62 to 92
- [ ] Idle loopback capture emits about 3.4 `data discontinuity` warnings per
      second from `soundcard`, and none while audio is playing — WASAPI
      reporting an idle render stream. Harmless, but it floods stderr and would
      bury a real warning during a meeting.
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
- [x] Silero replaces the energy detector, behind the same protocol: a quiet
      room went from 9 bursts of "speech" to none, and a real phrase from
      fragments too short to recognize to one continuous run
- [x] Recognition inventing "Продолжение следует..." from a quiet room is fixed
      at the source — that audio no longer reaches it. A confidence threshold
      was tried first and reverted: the invented text scored 0.887, with a
      no-speech probability of 0.000
- [ ] `VAD_SILENCE_TO_END_MS` is 900 ms because the energy detector fragmented
      speech and the pause glued it back. Silero does not fragment it, so the
      pause may now be shortened — the largest latency item the application owns
- [ ] Re-recognize a phrase on demand when confidence is low
- [ ] Prompt Whisper with the conversation context to improve terminology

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

## Phase 9 — Suggested replies

- [x] Notes about the meeting, written in the interface and sent with every
      question — the conversation window only knows what was already said, which
      at the start of a meeting is nothing
- [x] A reply suggested for what the other participant asked, in English to say
      and in Russian to check, from one call
- [x] Suggestion and translation run concurrently, not in turn
- [x] The reply is spoken by the existing prompter, with its highlighting, tempo,
      replay and barge-in
- [x] Nothing to answer is a normal outcome and is told apart from a failure
- [x] The microphone is off by default. With it open the application heard the
      user reading a suggestion out loud, translated them back to themselves and
      drove the endpoint to a 47 second round trip
- [x] One panel for the answer instead of two: the suggested reply and the
      phrase the prompter speaks were always the same English sentence
- [x] Automatic barge-in is off. The loopback captures the very headphones the
      prompter plays into, so its own voice cut phrases off after 0.4 s with
      nobody speaking; the stop button does the same thing and is never wrong
- [x] The meeting notes hold 6000 characters
- [x] A long answer scrolls instead of being cut off at the bottom
- [x] The log keeps both the turn and the reply suggested for it, with a switch
      between the two views, and the export carries both
- [x] Measured a faster model for suggestions: `claude-haiku-4.5` is 2786 ms
      median against sonnet's 4100, and its three answers were grounded in the
      notes. Kept sonnet as the default — three questions do not establish equal
      accuracy, and accuracy was the stated priority. `ANSWER_MODEL` switches it
- [x] Suggested answers are short enough to hold in the head and to fit on
      screen: 13-22 words against 30-40 before, and still naming the tool, the
      number or the thing rather than describing the area
- [x] The typed-input panel is gone and the device panel is packed tight; the
      room went to the answer, which now fits without scrolling
- [x] The answer holds the middle column over the full height of the window and
      is centred inside it, so the eyes rest at the centre of the screen instead
      of travelling to a corner for every reply. A running line was considered
      and rejected: the answer is short enough to need no scrolling, and a
      moving one would fight the karaoke highlight
- [x] A device combo box no longer decides how wide the window is. Windows
      device names run to forty characters and made the settings column wider
      than the answer beside it; the name is elided and kept as a tooltip
- [x] Answers are kept, not replaced: two arrows walk back through everything
      offered. The next suggestion arrives for anything — a throat cleared, a
      stray remark — and took the answer the user was about to say with it
- [x] A new answer does not move what is being read. It is added and counted,
      the position says there is something newer, and the voice leaves an older
      answer on screen alone
- [x] A window for the user's own prepared text: a centred column of a width the
      eye takes in without moving the head, in larger type, scrollable
- [ ] Check the user's pronunciation against the suggested answer — the other
      thing the microphone could be for, and the only reason to open it
- [ ] Measure how often the suggestion is actually usable in a real meeting.
      Live against the endpoint it answered from the notes correctly and stayed
      silent on a remark, but that is three questions, not a conversation
- [ ] The notes are lost when the application closes
- [ ] Suggestions are not recorded in the conversation log or the export

## Phase 10 — Rehearsal

- [x] An interviewer that asks from the meeting notes and follows up on the last
      answer — live it went "what are you working on" → "what part are you
      making faster" → "why is backprojection slower", 2.5-3.2 s per question
- [x] Questions travel the inbound pipeline, so the translation, the suggested
      reply and the log all work unchanged
- [x] The user's answer is recognized as English, by a recognizer of its own
      sharing the one loaded model — the inbound one is busy replaying questions
- [x] The meeting's outbound pipeline stands down while rehearsing, so English
      spoken as practice is not translated as though it were Russian
- [x] The microphone opens for the rehearsal and closes when it ends
- [x] A voice of its own for the interviewer, and the gate closes the microphone
      while it speaks so the question is not recorded as the answer to it
- [x] A pause inside an answer no longer ends it. The segmenter cuts an
      utterance after 900 ms, so thinking mid-sentence split one answer in two:
      the first half was taken as the answer and the second arrived after the
      next question had been asked and was recorded as the answer to that one.
      The rehearsal now keeps listening for `PRACTICE_ANSWER_CONTINUATION_S`
      after each fragment and joins them
- [x] The answer window does not open until the suggested reply has been offered
      and read out. The reply is written while the question is still being
      spoken, so listening straight after asking ended the turn before the user
      had read anything — and what ended it was usually the prompter's own voice
      coming back through the microphone
- [x] Speech heard while the prompter is speaking is not an answer, and speech
      that comes back as nothing recognizable does not end the turn
- [x] A rehearsal with suggestions switched off waits for none of that:
      `PRACTICE_REPLY_GRACE_S` is how long it takes to notice nobody is
      preparing a reply
- [x] Waiting for the answer is its own module — there is more to a turn of
      listening than a microphone, and none of it is about what to ask next
- [ ] The interviewer's voice is downloaded on first use (~60 MB) and there is
      no sign of that in the interface; the first question just arrives late
- [ ] Say something about the answer: grammar, word choice, whether it was
      complete. Rehearsal currently asks, it does not teach
- [ ] Nothing stops a rehearsal from starting with empty notes, and the
      questions are then generic

## Phase 11 — Working with a text

- [x] A window over the meeting, opened from the button next to "Завершить".
      Not modal and not cleared when it is closed: the conversation behind it
      keeps being translated, and a text is usually wanted next to the
      conversation that produced it
- [x] Academic translation of a whole pasted passage, with its own token budget
      and deadline — the conversational ones would truncate a paragraph
- [x] The direction is read from the text and stated back, so nobody picks a
      language. Counted in words, not letters: a Russian paragraph about
      Computer Science has more Latin letters in it than Cyrillic ones
- [x] The range of questions a text deals with and the author's positions on
      them, in English at B1 — it is read out loud to somebody who has not seen
      the text
- [x] The two columns run as separate tasks: one waiting never blocks the other,
      and neither blocks the meeting
- [x] Without a key the window says so rather than doing nothing
- [x] A window and a button per tool instead of one window with two columns:
      they are wanted at different moments, and a window that does only the
      thing that was asked for needs no reading before it can be used
- [x] The analysis is connected prose of 120-180 words, not a list. It is read
      out loud to somebody who has not seen the text, and a list read out loud
      sounds like a list being read out loud
- [x] Pointing at a word of the analysis pronounces that word, in the
      prompter's own voice. A word rather than the whole paragraph: the
      paragraph can be read, and what cannot be read is how one word sounds
- [x] Pointing is only an answer when the cursor rests. Nothing fires while it
      travels, a word already spoken waits until the cursor has been elsewhere,
      and a point below the text or past the end of a line is not a word — Qt
      maps those onto the nearest character
- [x] A translated text is checked against its original in a second pass before
      it is shown. Measured on a news article, the unchecked drafts invented
      "международное" in "международное сотрудничество", turned `early
      investment` into "своевременные инвестиции", transliterated `recycling`
      and promoted `underground water resources` to "водоносные горизонты".
      Asking for fidelity in the prompt prevented none of it
- [ ] The pasted texts are lost when the application closes
- [ ] Measure how long a real paper's worth of text takes, and whether
      `TEXT_DESK_MAX_CHARS` is the right place to cut
- [ ] Speak the analysis with the prompter, so it can be rehearsed rather than
      only read

## Phase 12 — Not on the shared screen

- [x] Every window of the application is kept out of screen capture, on by
      default. Sharing a screen otherwise shows the other participant subtitles
      of their own speech, the answer being suggested and the log of the
      conversation — beside the slide the user meant to show
- [x] Windows' own `SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE`.
      Verified here: affinity reads back as `0x11` and survives a window being
      closed and reopened, which the two text windows do constantly
- [x] `WDA_MONITOR` rejected as a fallback: it paints the window black in the
      capture, and a black rectangle following the user around a shared screen
      is more distracting than the window it replaces
- [x] The taskbar button goes with them, under the same switch. Capture
      affinity says nothing about it: the taskbar is a window of its own and is
      captured as part of the desktop with the button on it
- [x] `ITaskbarList::DeleteTab` rather than the `WS_EX_TOOLWINDOW` style, which
      would also rebuild the frame without the minimize and maximize buttons and
      drop the window out of Alt+Tab — three changes where one was wanted.
      Alt+Tab still reaches the assistant, which is how the user gets back to it
- [x] Applied again a beat after a window appears: the shell creates the button
      as the window becomes visible, which can be after Qt says it is shown, and
      deleting a button that does not exist yet does nothing
- [x] Where Windows cannot do it the switch is disabled and says why, rather
      than silently doing nothing and being believed
- [x] `Ctrl+Alt+A` brings the window back from anywhere and sends it away
      again. Alt+Tab still reaches it — measured, no window style changed — but
      the task switcher is itself part of a shared screen and shows the
      application's name for as long as it is held
- [x] The combination is given back when the window closes, and one that is
      already taken is reported in the status bar at start-up
- [x] The native event filter is a separate object from the `QObject` that owns
      it. PySide6 never calls the virtual on a class inheriting both: measured,
      it received no messages at all where a plain filter received every one
- [ ] The combination is fixed in settings; there is no way to change it from
      the interface, and no sign of which key it is except at start-up
- [ ] Menus, combo box drop-downs and tooltips are separate windows and are not
      marked, so one can show up in a share while it is open
- [ ] The switch is not remembered between sessions

## Phase 6 — Conversation Manager

- [x] The conversation is recorded as data, not as items in a list widget
- [x] The record and the translator's context window are separate lengths
- [x] Turns are ordered by when they were said, not by when their translation
      came back — the pipelines run at different speeds and interleave
- [x] Export to Markdown, with times relative to the start of the meeting
- [x] The translation client is built at start-up: importing it takes 2.3 s of
      uninterruptible work, which used to freeze the interface on the first phrase
- [x] Export either to the usual place in one click, or to a chosen file

## Phase 7 — Performance

- [x] Measure where the translation latency is: 92% of it lands before the
      first delta, and conversation context costs nothing
- [x] Bound the whole reply, not just the gap between reads — one took 32 s
- [x] Model warm-up: recognition, the voice and the translation client are all
      built at start-up, behind an interface that is already usable
- [x] Measured and rejected: sentence by sentence synthesis, prompt caching and
      connection warm-up — none of them has anything to gain here
- [ ] The 900 ms VAD pause is the largest remaining item the application owns;
      shortening it split "computer science" in two, so it needs a better
      segmenter rather than a smaller number
- [ ] Queue and buffer tuning, once there is a meeting that stresses them

## Phase 8 — Packaging

- [x] Windows build: `python packaging/build.py` produces a 368 MB folder in
      three minutes. One folder rather than one file — the application loads a
      model, a voice and CUDA libraries by path, and a single-file build moves
      those paths on every start
- [x] Paths are measured from the executable in a build and from the source tree
      otherwise, so the key, the models, the logs and the exports are where a
      user would look for them
- [x] `--gpu` bundles the CUDA runtime; without it the build recognizes on the
      CPU, as it does from source. A choice because cuBLAS and cuDNN together
      are several times the size of the rest of the build
- [x] The Silero model is bundled. It is a file inside its package rather than
      an import, and the first build fell back to the energy detector — found by
      running the executable and reading its log
- [x] Piper's espeak data is bundled. A native module reads it, and a native
      module does not raise when its data is missing: the second build reached
      "Loading Piper voice" and the window vanished with nothing after it
- [x] No key, no models and no conversations in the build
- [x] A missing key is said in the status bar, naming the file and the folder,
      and it stays there. It used to be a line in the log while the meeting went
      untranslated through the mock provider
- [x] Half a downloaded voice is thrown away and fetched again. Closing the
      window during a first start left the model without its settings, and
      judging the voice present by the model alone made that permanent
- [ ] An icon of its own, and a version resource on the executable
- [ ] Nothing is signed, so Windows SmartScreen warns on first run
- [ ] Measure a cold start of the build against a cold start from source
