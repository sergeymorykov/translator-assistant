"""Main window.

Holds no business logic: it publishes user intents on the bus and renders what
the :class:`~ui.event_bridge.EventBridge` reports. It never calls a service and
never decides what happens next.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from config import settings
from core.event_bus import EventBus
from core.events.answer import MeetingBriefChanged
from core.events.base import PipelineId
from core.events.practice import PracticeStartRequested, PracticeStopRequested
from core.events.prompter import PrompterReplayRequested, StopPlaybackRequested
from core.events.ui import (
    AnswerToggleRequested,
    ConversationClearRequested,
    ConversationExportRequested,
    DeviceSelectionRequested,
    MicrophoneMuteToggled,
    PrompterSpeedRequested,
    PrompterToggleRequested,
    SimulatedUtteranceRequested,
    StartSessionRequested,
    StopSessionRequested,
)
from core.models.audio import AudioDeviceInfo
from core.models.enums import AudioDeviceRole, PlaybackStopReason
from ui.event_bridge import EventBridge
from ui.panels.answer_panel import AnswerPanel
from ui.panels.brief_panel import BriefPanel
from ui.panels.conversation_panel import ConversationPanel
from ui.panels.device_panel import DevicePanel
from ui.panels.input_panel import InputPanel
from ui.panels.practice_panel import PracticePanel
from ui.panels.remote_panel import RemotePanel
from ui.panels.status_panel import StatusPanel
from ui.theme import STYLESHEET

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """The application window."""

    closed = Signal()
    """Emitted when the user closes the window, so shutdown can be awaited."""

    def __init__(self, bus: EventBus, bridge: EventBridge) -> None:
        super().__init__()
        self._bus = bus
        self._bridge = bridge
        self.setWindowTitle(f"{settings.PROJECT_NAME} {settings.VERSION}")
        self.resize(1100, 720)
        self.setStyleSheet(STYLESHEET)

        self._remote = RemotePanel()
        self._answer = AnswerPanel()
        self._brief = BriefPanel()
        self._practice = PracticePanel()
        self._conversation = ConversationPanel()
        self._devices = DevicePanel()
        self._input = InputPanel()
        self._status = StatusPanel()
        self._start = QPushButton("Начать встречу")
        self._stop = QPushButton("Завершить")

        self.setCentralWidget(self._build_layout())
        self.statusBar().addPermanentWidget(self._status, 1)
        self._connect_controls()
        self._connect_bridge()
        self._set_running(False)

    # -- layout ------------------------------------------------------------

    def _build_layout(self) -> QWidget:
        # What they said and what to say back. One panel for the answer, not
        # two: the suggested reply and the phrase the prompter speaks are the
        # same English sentence, and two copies read as two different answers.
        conversation_area = QSplitter(Qt.Orientation.Horizontal)
        conversation_area.addWidget(self._remote)
        conversation_area.addWidget(self._answer)
        conversation_area.setSizes([520, 620])

        lower = QSplitter(Qt.Orientation.Horizontal)
        lower.addWidget(self._conversation)
        lower.addWidget(self._build_side_column())
        lower.setSizes([700, 400])

        vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.addWidget(conversation_area)
        vertical.addWidget(lower)
        vertical.setSizes([420, 300])

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addLayout(self._build_session_controls())
        layout.addWidget(vertical, stretch=1)
        return root

    def _build_session_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        controls.addWidget(self._start)
        controls.addWidget(self._stop)
        controls.addStretch(1)
        return controls

    def _build_side_column(self) -> QWidget:
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._brief, stretch=1)
        layout.addWidget(self._practice)
        layout.addWidget(self._input)
        layout.addWidget(self._devices)
        return column

    # -- wiring ------------------------------------------------------------

    def _connect_controls(self) -> None:
        """User actions become intents on the bus."""
        self._start.clicked.connect(self._request_start)
        self._stop.clicked.connect(self._request_stop)
        self._input.utterance_requested.connect(self._request_utterance)
        self._answer.replay_requested.connect(self._request_replay)
        self._answer.stop_requested.connect(self._request_stop_playback)
        self._answer.prompter_toggled.connect(self._request_prompter_toggle)
        self._answer.speed_requested.connect(self._request_prompter_speed)
        self._conversation.clear_requested.connect(self._request_clear)
        self._conversation.export_requested.connect(self._request_export)
        self._devices.device_selected.connect(self._request_device)
        self._devices.microphone_toggled.connect(self._request_microphone)
        self._brief.brief_changed.connect(self._publish_brief)
        self._answer.answers_toggled.connect(self._request_answers)
        self._practice.start_requested.connect(self._request_practice_start)
        self._practice.stop_requested.connect(self._request_practice_stop)

    def _connect_bridge(self) -> None:
        """Bus events become what is on screen."""
        bridge = self._bridge
        bridge.remote_heard.connect(self._remote.show_heard)
        bridge.remote_understood.connect(self._remote.show_translation)
        bridge.local_heard.connect(self._answer.show_heard)
        bridge.prompt_streaming.connect(self._answer.show_streaming_prompt)
        bridge.prompt_ready.connect(self._answer.show_prompt)
        bridge.playback_started.connect(self._answer.show_playing)
        bridge.playback_finished.connect(self._answer.show_finished)
        bridge.playback_cancelled.connect(self._answer.show_cancelled)
        bridge.prompter_enabled_changed.connect(self._answer.set_prompter_enabled)
        bridge.prompter_speed_changed.connect(self._answer.set_speed)
        bridge.word_spoken.connect(self._answer.highlight_word)
        bridge.answer_pending.connect(self._answer.show_thinking)
        bridge.answer_suggested.connect(self._answer.show_answer)
        bridge.answer_declined.connect(self._answer.show_declined)
        bridge.practice_running.connect(self._practice.show_running)
        bridge.practice_question.connect(self._practice.show_question)
        bridge.practice_answer.connect(self._practice.show_answer)
        bridge.turn_recorded.connect(self._conversation.add_turn)
        bridge.turn_updated.connect(self._conversation.update_turn)
        bridge.conversation_cleared.connect(self._on_conversation_cleared)
        bridge.conversation_exported.connect(self._conversation.show_exported)
        bridge.session_running.connect(self._set_running)
        bridge.pipeline_state_changed.connect(self._status.show_pipeline_state)
        bridge.service_health_changed.connect(self._status.show_service_health)
        bridge.latency_measured.connect(self._status.show_latency)
        bridge.latency_exceeded.connect(self._status.show_latency_exceeded)
        bridge.devices_enumerated.connect(self._devices.show_devices)
        bridge.error_occurred.connect(self._on_error)

    # -- intents -----------------------------------------------------------

    def _request_start(self) -> None:
        self._bus.publish(StartSessionRequested())

    def _request_stop(self) -> None:
        self._bus.publish(StopSessionRequested())

    def _request_utterance(self, pipeline: PipelineId, text: str) -> None:
        self._bus.publish(SimulatedUtteranceRequested(pipeline=pipeline, text=text))

    def _request_replay(self) -> None:
        self._bus.publish(PrompterReplayRequested(pipeline=PipelineId.OUTBOUND))

    def _request_stop_playback(self) -> None:
        self._bus.publish(
            StopPlaybackRequested(
                pipeline=PipelineId.OUTBOUND, reason=PlaybackStopReason.USER
            )
        )

    def _request_prompter_toggle(self, enabled: bool) -> None:
        self._bus.publish(PrompterToggleRequested(pipeline=PipelineId.OUTBOUND, enabled=enabled))

    def _request_prompter_speed(self, speed: float) -> None:
        self._bus.publish(PrompterSpeedRequested(pipeline=PipelineId.OUTBOUND, speed=speed))

    def _request_microphone(self, listening: bool) -> None:
        self._bus.publish(MicrophoneMuteToggled(muted=not listening))

    def _publish_brief(self, brief: str) -> None:
        self._bus.publish(MeetingBriefChanged(brief=brief))

    def _request_answers(self, enabled: bool) -> None:
        self._bus.publish(AnswerToggleRequested(pipeline=PipelineId.INBOUND, enabled=enabled))

    def _request_practice_start(self) -> None:
        self._bus.publish(PracticeStartRequested())

    def _request_practice_stop(self) -> None:
        self._bus.publish(PracticeStopRequested())

    def _request_clear(self) -> None:
        self._bus.publish(ConversationClearRequested())

    def _request_export(self, path: str) -> None:
        self._bus.publish(ConversationExportRequested(path=path))

    def _request_device(self, role: AudioDeviceRole, device: AudioDeviceInfo) -> None:
        self._bus.publish(DeviceSelectionRequested(role=role, device=device))

    # -- rendering ---------------------------------------------------------

    def _set_running(self, running: bool) -> None:
        self._start.setEnabled(not running)
        self._stop.setEnabled(running)
        self._input.set_enabled_state(running)

    def _on_conversation_cleared(self) -> None:
        self._conversation.clear()
        self._remote.clear()
        self._answer.clear()

    def _on_error(self, source: str, message: str) -> None:
        self.statusBar().showMessage(f"{source}: {message}", 8000)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        """Let the entry point shut the services down before the loop ends."""
        self.closed.emit()
        event.accept()
