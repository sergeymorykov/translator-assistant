"""Bridge between the event bus and Qt.

Widgets must not know event types or the order stages run in - that is business
logic, and ARCHITECTURE.md keeps it out of the UI. This bridge re-emits what
happened as Qt signals, and nothing else in the interface touches the bus: the
separate window's signals live in :mod:`ui.text_desk_bridge`, which this one
owns and attaches, so subscription still happens in exactly one place.

It runs inside the qasync loop, which is the Qt thread, so emitting directly
from the handlers is safe.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.answer import AnswerDeclined, AnswerRequested, AnswerSuggested
from core.events.audio import AudioDevicesEnumerated
from core.events.base import Event, PipelineId
from core.events.conversation import (
    ConversationCleared,
    ConversationExported,
    ConversationTurnUpdated,
    ConversationUpdated,
)
from core.events.practice import (
    PracticeAnswerHeard,
    PracticeQuestionAsked,
    PracticeStateChanged,
)
from core.events.prompter import (
    PlaybackCancelled,
    PrompterEnabledChanged,
    PrompterPlaybackFinished,
    PrompterPlaybackStarted,
    PrompterSpeedChanged,
    PrompterWordSpoken,
)
from core.events.stt import TranscriptFinalized, TranscriptPartial
from core.events.system import (
    ErrorOccurred,
    LatencyBudgetExceeded,
    LatencyMeasured,
    PipelineStateChanged,
    ServiceHealthChanged,
    SessionStarted,
    SessionStopped,
)
from core.events.translation import (
    TranslationCompleted,
    TranslationPartial,
    TranslationSkipped,
)
from ui.text_desk_bridge import TextDeskBridge

logger = logging.getLogger(__name__)

_KEEP_ALL = OverflowPolicy.UNBOUNDED
"""The interface must not silently skip subtitles or log entries."""


class EventBridge(QObject):
    """Re-emits bus events as Qt signals."""

    # Inbound pipeline: understanding the other person.
    remote_heard = Signal(str, float)
    """Recognized English speech of the other person, with confidence."""
    remote_understood = Signal(str)
    """Russian translation shown to the user."""

    # Outbound pipeline: the voice prompter.
    local_heard = Signal(str, float)
    """Recognized Russian speech of the user, with confidence."""
    prompt_ready = Signal(str)
    """English phrase for the user to say."""
    prompt_streaming = Signal(str)
    """Partial English phrase while the translator is still writing it."""

    # Suggested replies to the other participant.
    answer_pending = Signal(str)
    """A reply is being worked out for the question just asked."""
    answer_suggested = Signal(str, str)
    """What to say back, in English and in Russian."""
    answer_declined = Signal(str, bool)
    """Why there is no suggestion, and whether that was a failure."""

    # Rehearsal.
    practice_running = Signal(bool, str)
    practice_question = Signal(str, int)
    practice_answer = Signal(str, float)

    # Prompter playback.
    playback_started = Signal(str)
    playback_finished = Signal(float)
    playback_cancelled = Signal(str, float)
    prompter_enabled_changed = Signal(bool, str)
    prompter_speed_changed = Signal(float)
    """The tempo actually in force, which may be clamped from what was asked."""
    word_spoken = Signal(int, int)
    """Character range of the word being pronounced right now."""

    # Conversation log.
    turn_recorded = Signal(object)
    turn_updated = Signal(object)
    """A turn already on screen gained its suggested reply."""
    conversation_cleared = Signal()
    conversation_exported = Signal(str, int)
    """Where the conversation was saved, and how many turns went into it."""

    # Status.
    session_running = Signal(bool)
    pipeline_state_changed = Signal(object, object)
    service_health_changed = Signal(object, object, str)
    latency_measured = Signal(object, float)
    latency_exceeded = Signal(float, object)
    error_occurred = Signal(str, str)
    devices_enumerated = Signal(object)

    def __init__(self, bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bus = bus
        self._subscriptions: list[Subscription] = []
        self.text_desk = TextDeskBridge(bus, self)
        """The separate window's own signals, attached and released with this."""

    def attach(self) -> None:
        """Subscribe to everything the interface displays."""
        if self._subscriptions:
            return
        self._subscriptions = [
            *self._attach_pipelines(),
            *self._attach_prompter(),
            *self._attach_status(),
            *self.text_desk.subscribe(),
        ]

    def detach(self) -> None:
        """Unsubscribe from the bus."""
        for subscription in self._subscriptions:
            self._bus.unsubscribe(subscription)
        self._subscriptions.clear()

    # -- subscriptions -----------------------------------------------------

    def _attach_pipelines(self) -> list[Subscription]:
        subscribe = self._bus.subscribe
        return [
            subscribe(TranscriptPartial, self._on_transcript_partial, policy=_KEEP_ALL),
            subscribe(TranscriptFinalized, self._on_transcript_final, policy=_KEEP_ALL),
            subscribe(TranslationPartial, self._on_translation_partial, policy=_KEEP_ALL),
            subscribe(TranslationCompleted, self._on_translation_completed, policy=_KEEP_ALL),
            subscribe(TranslationSkipped, self._on_translation_skipped, policy=_KEEP_ALL),
            subscribe(ConversationUpdated, self._on_turn, policy=_KEEP_ALL),
            subscribe(ConversationTurnUpdated, self._on_turn_updated, policy=_KEEP_ALL),
            subscribe(ConversationCleared, self._on_cleared, policy=_KEEP_ALL),
            subscribe(ConversationExported, self._on_exported, policy=_KEEP_ALL),
            subscribe(AnswerRequested, self._on_answer_pending, policy=_KEEP_ALL),
            subscribe(AnswerSuggested, self._on_answer_suggested, policy=_KEEP_ALL),
            subscribe(AnswerDeclined, self._on_answer_declined, policy=_KEEP_ALL),
            subscribe(PracticeStateChanged, self._on_practice_state, policy=_KEEP_ALL),
            subscribe(PracticeQuestionAsked, self._on_practice_question, policy=_KEEP_ALL),
            subscribe(PracticeAnswerHeard, self._on_practice_answer, policy=_KEEP_ALL),
        ]

    def _attach_prompter(self) -> list[Subscription]:
        subscribe = self._bus.subscribe
        return [
            subscribe(PrompterPlaybackStarted, self._on_playback_started, policy=_KEEP_ALL),
            subscribe(PrompterPlaybackFinished, self._on_playback_finished, policy=_KEEP_ALL),
            subscribe(PlaybackCancelled, self._on_playback_cancelled, policy=_KEEP_ALL),
            subscribe(PrompterEnabledChanged, self._on_prompter_enabled, policy=_KEEP_ALL),
            subscribe(PrompterSpeedChanged, self._on_prompter_speed, policy=_KEEP_ALL),
            subscribe(PrompterWordSpoken, self._on_word_spoken, policy=_KEEP_ALL),
        ]

    def _attach_status(self) -> list[Subscription]:
        subscribe = self._bus.subscribe
        return [
            subscribe(SessionStarted, self._on_session_started, policy=_KEEP_ALL),
            subscribe(SessionStopped, self._on_session_stopped, policy=_KEEP_ALL),
            subscribe(PipelineStateChanged, self._on_pipeline_state, policy=_KEEP_ALL),
            subscribe(ServiceHealthChanged, self._on_service_health, policy=_KEEP_ALL),
            subscribe(LatencyMeasured, self._on_latency, policy=_KEEP_ALL),
            subscribe(LatencyBudgetExceeded, self._on_latency_exceeded, policy=_KEEP_ALL),
            subscribe(ErrorOccurred, self._on_error, policy=_KEEP_ALL),
            subscribe(AudioDevicesEnumerated, self._on_devices, policy=_KEEP_ALL),
        ]

    # -- handlers ----------------------------------------------------------

    async def _on_transcript_partial(self, event: TranscriptPartial) -> None:
        self._emit_heard(event, event.text, event.confidence)

    async def _on_transcript_final(self, event: TranscriptFinalized) -> None:
        self._emit_heard(event, event.text, event.confidence)

    def _emit_heard(self, event: Event, text: str, confidence: float) -> None:
        """Recognized speech goes to the panel of whoever said it."""
        if event.pipeline is PipelineId.INBOUND:
            self.remote_heard.emit(text, confidence)
        else:
            self.local_heard.emit(text, confidence)

    async def _on_translation_partial(self, event: TranslationPartial) -> None:
        if event.pipeline is PipelineId.INBOUND:
            self.remote_understood.emit(event.text_so_far)
        else:
            self.prompt_streaming.emit(event.text_so_far)

    async def _on_translation_completed(self, event: TranslationCompleted) -> None:
        if event.pipeline is PipelineId.INBOUND:
            self.remote_understood.emit(event.translated_text)
        else:
            self.prompt_ready.emit(event.translated_text)

    async def _on_translation_skipped(self, event: TranslationSkipped) -> None:
        """Degraded mode: the original text is what the user gets to see."""
        if event.pipeline is PipelineId.INBOUND:
            self.remote_understood.emit(event.source_text)
        else:
            self.prompt_ready.emit(event.source_text)

    async def _on_turn(self, event: ConversationUpdated) -> None:
        self.turn_recorded.emit(event.turn)

    async def _on_turn_updated(self, event: ConversationTurnUpdated) -> None:
        self.turn_updated.emit(event.turn)

    async def _on_cleared(self, event: ConversationCleared) -> None:
        self.conversation_cleared.emit()

    async def _on_exported(self, event: ConversationExported) -> None:
        self.conversation_exported.emit(event.path, event.turns)

    async def _on_answer_pending(self, event: AnswerRequested) -> None:
        self.answer_pending.emit(event.question)

    async def _on_answer_suggested(self, event: AnswerSuggested) -> None:
        self.answer_suggested.emit(event.answer.english, event.answer.russian)

    async def _on_answer_declined(self, event: AnswerDeclined) -> None:
        self.answer_declined.emit(event.reason, event.failed)

    async def _on_practice_state(self, event: PracticeStateChanged) -> None:
        self.practice_running.emit(event.running, event.reason)

    async def _on_practice_question(self, event: PracticeQuestionAsked) -> None:
        self.practice_question.emit(event.question, event.index)

    async def _on_practice_answer(self, event: PracticeAnswerHeard) -> None:
        self.practice_answer.emit(event.answer, event.confidence)

    async def _on_playback_started(self, event: PrompterPlaybackStarted) -> None:
        self.playback_started.emit(event.text)

    async def _on_playback_finished(self, event: PrompterPlaybackFinished) -> None:
        self.playback_finished.emit(event.played_ms)

    async def _on_playback_cancelled(self, event: PlaybackCancelled) -> None:
        self.playback_cancelled.emit(event.reason.value, event.played_ms)

    async def _on_prompter_enabled(self, event: PrompterEnabledChanged) -> None:
        self.prompter_enabled_changed.emit(event.enabled, event.reason)

    async def _on_prompter_speed(self, event: PrompterSpeedChanged) -> None:
        self.prompter_speed_changed.emit(event.speed)

    async def _on_word_spoken(self, event: PrompterWordSpoken) -> None:
        self.word_spoken.emit(event.word.start, event.word.end)

    async def _on_session_started(self, event: SessionStarted) -> None:
        self.session_running.emit(True)

    async def _on_session_stopped(self, event: SessionStopped) -> None:
        self.session_running.emit(False)

    async def _on_pipeline_state(self, event: PipelineStateChanged) -> None:
        self.pipeline_state_changed.emit(event.pipeline, event.state)

    async def _on_service_health(self, event: ServiceHealthChanged) -> None:
        self.service_health_changed.emit(event.service, event.health, event.detail)

    async def _on_latency(self, event: LatencyMeasured) -> None:
        self.latency_measured.emit(event.stage, event.elapsed_ms)

    async def _on_latency_exceeded(self, event: LatencyBudgetExceeded) -> None:
        self.latency_exceeded.emit(event.total_ms, event.slowest_stage)

    async def _on_error(self, event: ErrorOccurred) -> None:
        self.error_occurred.emit(event.source, event.message)

    async def _on_devices(self, event: AudioDevicesEnumerated) -> None:
        self.devices_enumerated.emit(event.devices)
