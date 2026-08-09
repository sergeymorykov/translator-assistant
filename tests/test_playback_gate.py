"""The prompter must not be heard by the pipeline that listens to the meeting.

Loopback captures the whole mix of the output device, and the prompter plays
into that same device, so without a gate every synthesized phrase comes back as
"the other person is speaking". Found on real hardware, kept honest here.
"""

from __future__ import annotations

import asyncio

from audio.playback_gate import PlaybackGate
from audio.segmenter import UtteranceSegmenter
from audio.vad import VoiceActivityDetector
from core.event_bus import EventBus
from core.events.audio import AudioChunkCaptured, SpeechStarted, UtteranceCaptured
from core.events.base import PipelineId
from core.events.prompter import (
    PlaybackCancelled,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    SpeechSynthesisCompleted,
)
from core.models.audio import AudioFrame
from core.models.enums import PlaybackStopReason
from tests.conftest import record_all
from tests.fake_audio import tone


class AlwaysSpeech:
    """A detector that hears speech in everything, to isolate the gate."""

    def is_speech(self, frame: AudioFrame) -> bool:
        return True

    def reset(self) -> None:
        return None


def test_the_detector_stub_satisfies_the_protocol() -> None:
    assert isinstance(AlwaysSpeech(), VoiceActivityDetector)


async def started_gate(bus: EventBus) -> PlaybackGate:
    """A gate already following the bus."""
    gate = PlaybackGate(bus, tail_ms=0.0)
    gate.start()
    return gate


async def test_the_gate_is_open_when_nothing_is_playing(bus: EventBus) -> None:
    gate = await started_gate(bus)
    assert gate.is_open


async def test_the_gate_closes_while_the_prompter_speaks(bus: EventBus) -> None:
    gate = await started_gate(bus)
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    assert gate.is_echoing


async def test_the_gate_reopens_after_playback(bus: EventBus) -> None:
    gate = await started_gate(bus)
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    bus.publish(PrompterPlaybackFinished(pipeline=PipelineId.OUTBOUND, played_ms=500.0))
    await bus.drain()
    assert gate.is_open


async def test_the_gate_reopens_after_a_cancelled_phrase(bus: EventBus) -> None:
    gate = await started_gate(bus)
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    bus.publish(
        PlaybackCancelled(
            pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.USER, played_ms=100.0
        )
    )
    await bus.drain()
    assert gate.is_open


async def test_the_gate_holds_until_the_sound_ends_not_the_synthesis(bus: EventBus) -> None:
    """A local voice generates a four second phrase in a quarter of a second.

    Reopening when synthesis ended left three and a half seconds of the prompter
    talking into an open gate, and every word of it was recorded as the other
    participant asking something. Observed in a real meeting.
    """
    gate = PlaybackGate(bus)
    gate.start()
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="a long phrase"))
    await bus.drain()

    bus.publish(
        SpeechSynthesisCompleted(
            pipeline=PipelineId.OUTBOUND, duration_ms=4000.0, chunk_count=100
        )
    )
    await bus.drain()

    assert gate.is_echoing, "the phrase is still being heard"
    gate.stop()


def test_the_queue_holds_a_whole_phrase() -> None:
    """A local voice hands over the phrase at once, so it must all fit.

    At ten seconds a thirteen second answer lost its tail: dozens of blocks
    dropped and the prompter stopped mid-sentence.
    """
    from audio.playback import _QUEUE_LIMIT
    from config import settings

    assert _QUEUE_LIMIT * settings.TTS_CHUNK_MS / 1000 >= 30.0


async def test_the_tail_keeps_the_gate_closed_briefly(bus: EventBus) -> None:
    """Loopback lags behind playback, so the gate cannot reopen instantly."""
    gate = PlaybackGate(bus, tail_ms=10_000.0)
    gate.start()
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    bus.publish(PrompterPlaybackFinished(pipeline=PipelineId.OUTBOUND, played_ms=500.0))
    await bus.drain()
    assert gate.is_echoing


async def test_stop_reopens_the_gate(bus: EventBus) -> None:
    gate = PlaybackGate(bus, tail_ms=10_000.0)
    gate.start()
    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    gate.stop()
    assert gate.is_open


# -- the fault this exists to prevent --------------------------------------


async def test_the_prompter_is_not_recorded_as_the_other_person(bus: EventBus) -> None:
    """The exact fault seen on real hardware: the prompter heard as the remote."""
    listener = record_all(bus)
    gate = await started_gate(bus)
    segmenter = UtteranceSegmenter(
        bus, PipelineId.INBOUND, AlwaysSpeech(), gate=gate, silence_to_end_ms=50.0
    )
    segmenter.start()

    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="nice to meet you"))
    await bus.drain()
    for _ in range(20):
        bus.publish(AudioChunkCaptured(pipeline=PipelineId.INBOUND, frame=tone(512)))
    await bus.drain()

    assert listener.count(SpeechStarted) == 0, "our own prompter is not the other person"
    assert listener.count(UtteranceCaptured) == 0


async def test_the_meeting_is_still_heard_once_the_prompter_stops(bus: EventBus) -> None:
    """Gating must not deafen the application after the phrase is over."""
    listener = record_all(bus)
    gate = await started_gate(bus)
    segmenter = UtteranceSegmenter(
        bus, PipelineId.INBOUND, AlwaysSpeech(), gate=gate, min_utterance_ms=50.0
    )
    segmenter.start()

    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    bus.publish(PrompterPlaybackFinished(pipeline=PipelineId.OUTBOUND, played_ms=200.0))
    await bus.drain()
    await asyncio.sleep(0)

    for _ in range(10):
        bus.publish(AudioChunkCaptured(pipeline=PipelineId.INBOUND, frame=tone(512)))
    await bus.drain()

    assert listener.count(SpeechStarted) == 1


async def test_the_outbound_pipeline_is_never_gated(bus: EventBus) -> None:
    """The user speaking over their own prompt is expected and must be heard."""
    listener = record_all(bus)
    gate = await started_gate(bus)
    segmenter = UtteranceSegmenter(bus, PipelineId.OUTBOUND, AlwaysSpeech(), gate=None)
    segmenter.start()

    bus.publish(PrompterPlaybackStarted(pipeline=PipelineId.OUTBOUND, text="hello"))
    await bus.drain()
    for _ in range(5):
        bus.publish(AudioChunkCaptured(pipeline=PipelineId.OUTBOUND, frame=tone(512)))
    await bus.drain()

    assert listener.count(SpeechStarted) == 1
    assert gate.is_echoing
