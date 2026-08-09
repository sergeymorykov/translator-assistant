"""Barge-in, prompter control and graceful degradation in the running controller."""

from __future__ import annotations

import asyncio
from typing import cast

from core.event_bus import EventBus
from core.events.audio import SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId, new_correlation_id
from core.events.prompter import (
    PlaybackCancelled,
    PrompterEnabledChanged,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    PrompterReplayRequested,
    SpeechAudioChunkReady,
    SpeechSynthesisCompleted,
    StopPlaybackRequested,
)
from core.events.stt import TranscriptFinalized
from core.events.system import ServiceHealthChanged
from core.events.translation import TranslationCompleted, TranslationSkipped
from core.events.ui import PrompterToggleRequested
from core.models.enums import Language, PipelineState, PlaybackStopReason
from core.models.health import ServiceHealth, ServiceKind
from pipeline.controller import PipelineController
from services.stt import MockSpeechToTextProvider
from services.translation import MockTranslationProvider, strip_marker
from services.tts import MockTextToSpeechProvider
from tests.conftest import make_frame, record_all
from tests.harness import Harness, speak_into

# -- barge-in --------------------------------------------------------------


async def test_remote_speech_interrupts_the_prompter(bus: EventBus) -> None:
    """The user must hear the other person, not a pronunciation hint."""
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(
            Language.RU, transcripts=["длинная фраза для синтеза"]
        ),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(chunk_delay=0.01),
        barge_in=True,
    )
    controller.attach()
    await controller.start()

    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )
    # Wait until audio is actually being heard, not merely queued for synthesis.
    while listener.count(SpeechAudioChunkReady) < 2:
        await asyncio.sleep(0.005)
        await bus.drain()
    heard = listener.count(SpeechAudioChunkReady)

    bus.publish(SpeechStarted(correlation_id=new_correlation_id(), pipeline=PipelineId.INBOUND))
    await bus.drain()

    stops = listener.of(StopPlaybackRequested)
    cancels = listener.of(PlaybackCancelled)
    assert len(stops) == 1
    assert stops[0].reason is PlaybackStopReason.BARGE_IN  # type: ignore[attr-defined]
    assert len(cancels) == 1
    assert cancels[0].reason is PlaybackStopReason.BARGE_IN  # type: ignore[attr-defined]
    assert cancels[0].played_ms > 0, "the interrupted phrase must report what was heard"  # type: ignore[attr-defined]
    assert listener.count(PrompterPlaybackFinished) == 0
    assert listener.count(SpeechAudioChunkReady) < heard + 5, "synthesis must stop promptly"
    assert not controller.is_playing
    await controller.stop()
    controller.detach()


async def test_remote_speech_interrupts_a_phrase_already_synthesized(bus: EventBus) -> None:
    """A voice faster than realtime finishes generating long before the sound.

    Treating the end of synthesis as the end of playback left barge-in with
    nothing to interrupt for most of every phrase, which on the local voice is
    over three seconds of a four second prompt.
    """
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(
            Language.RU, transcripts=["длинная фраза для синтеза"]
        ),
        translator=MockTranslationProvider(),
        # Instant synthesis: the whole phrase exists before a word is heard.
        tts=MockTextToSpeechProvider(chunk_delay=0.0),
        barge_in=True,
    )
    controller.attach()
    await controller.start()

    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )
    while listener.count(SpeechSynthesisCompleted) < 1:
        await asyncio.sleep(0.005)
        await bus.drain()
    synthesized = cast(SpeechSynthesisCompleted, listener.of(SpeechSynthesisCompleted)[0])

    audible_after_synthesis = controller.is_playing
    bus.publish(SpeechStarted(correlation_id=new_correlation_id(), pipeline=PipelineId.INBOUND))
    await bus.drain()

    assert audible_after_synthesis, "the phrase must still count as being heard"

    cancels = cast(list[PlaybackCancelled], listener.of(PlaybackCancelled))
    assert len(cancels) == 1
    assert cancels[0].reason is PlaybackStopReason.BARGE_IN
    assert cancels[0].played_ms < synthesized.duration_ms / 2, (
        "the report must state what was heard, not what was generated"
    )
    assert listener.count(PrompterPlaybackFinished) == 0
    assert not controller.is_playing
    await controller.stop()
    controller.detach()


async def test_the_prompter_is_not_interrupted_by_default(bus: EventBus) -> None:
    """Automatic interruption is off: the loopback hears the prompter itself.

    Measured live, its own voice came back as the other participant and cut
    phrases off after 0.4 s with nobody speaking. The stop button is the version
    of this that is never wrong.
    """
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN),
        outbound_stt=MockSpeechToTextProvider(Language.RU, transcripts=["длинная фраза"]),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(chunk_delay=0.01),
    )
    controller.attach()
    await controller.start()
    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.OUTBOUND,
            frame=make_frame(),
        )
    )
    while listener.count(SpeechAudioChunkReady) < 2:
        await asyncio.sleep(0.005)
        await bus.drain()

    bus.publish(SpeechStarted(correlation_id=new_correlation_id(), pipeline=PipelineId.INBOUND))
    await bus.drain()

    assert not listener.of(StopPlaybackRequested)
    assert not listener.of(PlaybackCancelled)
    assert controller.is_playing, "the phrase must keep going"
    await controller.stop()
    controller.detach()


async def test_the_stop_button_still_interrupts(harness: Harness) -> None:
    """Automatic is off; asking for it explicitly must still work."""
    harness.bus.publish(
        StopPlaybackRequested(
            pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.USER
        )
    )
    await harness.bus.drain()
    assert not harness.controller.is_playing


async def test_local_speech_does_not_interrupt(harness: Harness) -> None:
    harness.bus.publish(
        SpeechStarted(correlation_id=new_correlation_id(), pipeline=PipelineId.OUTBOUND)
    )
    await harness.bus.drain()
    assert harness.listener.count(StopPlaybackRequested) == 0


# -- prompter control ------------------------------------------------------


async def test_prompter_can_be_switched_off(harness: Harness) -> None:
    """Switching the voice off keeps the English text on screen."""
    harness.bus.publish(PrompterToggleRequested(enabled=False))
    await harness.bus.drain()
    await speak_into(harness, PipelineId.OUTBOUND, "привет")

    assert harness.listener.count(TranslationCompleted) == 1
    assert harness.listener.count(SpeechAudioChunkReady) == 0
    assert not harness.controller.prompter_enabled


async def test_replay_speaks_the_last_prompt_again(harness: Harness) -> None:
    await speak_into(harness, PipelineId.OUTBOUND, "повтори это")
    first = harness.listener.count(PrompterPlaybackStarted)

    harness.bus.publish(PrompterReplayRequested())
    await harness.bus.drain()

    assert harness.listener.count(PrompterPlaybackStarted) == first + 1


async def test_replay_without_a_prompt_does_nothing(harness: Harness) -> None:
    harness.bus.publish(PrompterReplayRequested())
    await harness.bus.drain()
    assert harness.listener.count(PrompterPlaybackStarted) == 0


async def test_replay_stays_silent_while_the_prompter_is_off(harness: Harness) -> None:
    """The button is still pressable, and pressing it must not start a voice."""
    await speak_into(harness, PipelineId.OUTBOUND, "повтори это")
    harness.bus.publish(
        PrompterToggleRequested(pipeline=PipelineId.OUTBOUND, enabled=False)
    )
    await harness.bus.drain()
    spoken = harness.listener.count(PrompterPlaybackStarted)

    harness.bus.publish(PrompterReplayRequested())
    await harness.bus.drain()

    assert harness.listener.count(PrompterPlaybackStarted) == spoken


# -- untrustworthy recognition ---------------------------------------------


async def test_an_invented_transcript_is_not_recorded(bus: EventBus) -> None:
    """A quiet loopback made recognition produce "You" and scored it 43%.

    It was recorded as something the other participant said, and a reply was
    suggested to it. Real speech in the same runs scored 62 to 92.
    """
    listener = record_all(bus)
    controller = PipelineController(
        bus,
        inbound_stt=MockSpeechToTextProvider(Language.EN, transcripts=["You"], confidence=0.43),
        outbound_stt=MockSpeechToTextProvider(Language.RU),
        translator=MockTranslationProvider(),
        tts=MockTextToSpeechProvider(chunk_delay=0.0),
    )
    controller.attach()
    await controller.start()

    bus.publish(
        UtteranceCaptured(
            correlation_id=new_correlation_id(),
            pipeline=PipelineId.INBOUND,
            frame=make_frame(),
        )
    )
    await bus.drain()
    await asyncio.sleep(0.05)
    await bus.drain()

    assert not listener.of(TranscriptFinalized), "it must not reach the screen"
    assert not listener.of(TranslationCompleted), "nor the log"
    await controller.stop()
    controller.detach()


async def test_speech_the_user_did_say_is_kept(harness: Harness) -> None:
    """The threshold must not cost real phrases; the mock scores them 95%."""
    await speak_into(harness, PipelineId.INBOUND, "what are your plans")

    assert harness.listener.of(TranscriptFinalized)


# -- degradation -----------------------------------------------------------


async def test_translation_failure_shows_the_original_text(harness: Harness) -> None:
    harness.translator.set_available(False)
    await speak_into(harness, PipelineId.INBOUND, "the meeting starts at five")

    skipped = harness.listener.of(TranslationSkipped)
    assert len(skipped) == 1
    assert skipped[0].source_text == "the meeting starts at five"  # type: ignore[attr-defined]
    assert harness.memory.window().turns[0].source_text == "the meeting starts at five"


async def test_translation_failure_degrades_the_pipeline_state(harness: Harness) -> None:
    harness.translator.set_available(False)
    await speak_into(harness, PipelineId.INBOUND, "hello")

    assert harness.controller.state_of(PipelineId.INBOUND) is PipelineState.DEGRADED
    health = harness.listener.of(ServiceHealthChanged)
    assert health[0].service is ServiceKind.TRANSLATION  # type: ignore[attr-defined]
    assert health[0].health is ServiceHealth.DEGRADED  # type: ignore[attr-defined]


async def test_one_failing_pipeline_does_not_stop_the_other(harness: Harness) -> None:
    """Inbound recognition dying must leave the prompter fully working."""
    harness.inbound_stt.set_available(False)
    await speak_into(harness, PipelineId.INBOUND, "ignored")
    await speak_into(harness, PipelineId.OUTBOUND, "это должно сработать")

    assert harness.controller.state_of(PipelineId.OUTBOUND) is not PipelineState.STOPPED
    completed = harness.listener.of(TranslationCompleted)
    assert len(completed) == 1
    assert strip_marker(completed[0].translated_text) == "это должно сработать"  # type: ignore[attr-defined]
    assert harness.listener.count(PrompterPlaybackFinished) == 1


async def test_tts_failure_keeps_the_text_and_silences_the_voice(harness: Harness) -> None:
    harness.tts.set_available(False)
    await speak_into(harness, PipelineId.OUTBOUND, "текст остаётся")

    assert harness.listener.count(TranslationCompleted) == 1
    assert harness.listener.count(SpeechAudioChunkReady) == 0
    disabled = harness.listener.of(PrompterEnabledChanged)
    assert disabled and disabled[-1].enabled is False  # type: ignore[attr-defined]
    assert not harness.controller.prompter_enabled


async def test_recovery_returns_the_pipeline_to_running(harness: Harness) -> None:
    harness.translator.set_available(False)
    await speak_into(harness, PipelineId.INBOUND, "first")
    assert harness.controller.state_of(PipelineId.INBOUND) is PipelineState.DEGRADED

    harness.translator.set_available(True)
    await speak_into(harness, PipelineId.INBOUND, "second")
    assert harness.controller.state_of(PipelineId.INBOUND) is PipelineState.RUNNING
