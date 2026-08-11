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
from core.events.text_desk import TextAnalysisRequested, TextTranslationRequested
from core.events.ui import (
    AnswerToggleRequested,
    ConversationClearRequested,
    ConversationExportRequested,
    DeviceSelectionRequested,
    MicrophoneMuteToggled,
    PrompterSpeedRequested,
    PrompterToggleRequested,
    StartSessionRequested,
    StopSessionRequested,
)
from core.models.audio import AudioDeviceInfo
from core.models.enums import AudioDeviceRole, PlaybackStopReason
from ui.dialogs.text_tool_windows import TextToolWindows
from ui.event_bridge import EventBridge
from ui.global_hotkey import WindowHotkey
from ui.panels.answer_panel import AnswerPanel
from ui.panels.brief_panel import BriefPanel
from ui.panels.conversation_panel import ConversationPanel
from ui.panels.device_panel import DevicePanel
from ui.panels.practice_panel import PracticePanel
from ui.panels.remote_panel import RemotePanel
from ui.panels.status_panel import StatusPanel
from ui.theme import STYLESHEET
from ui.widgets.capture_shield import CaptureShield

logger = logging.getLogger(__name__)

_MIN_FLANK = 340
"""Narrowest either side column is set to, so the answer is not the whole window."""

_HOTKEY_NOTICE_MS = 15000
"""Long enough to read once. With no taskbar button, it is how to get back."""


class MainWindow(QMainWindow):
    """The application window."""

    closed = Signal()
    """Emitted when the user closes the window, so shutdown can be awaited."""

    def __init__(self, bus: EventBus, bridge: EventBridge) -> None:
        super().__init__()
        self._bus = bus
        self._bridge = bridge
        self.setWindowTitle(f"{settings.PROJECT_NAME} {settings.VERSION}")
        # Wider than it was: the answer holds a column of its own between the
        # conversation and the settings, and all three have to fit beside it.
        self.resize(1360, 760)
        self.setStyleSheet(STYLESHEET)

        self._remote = RemotePanel()
        self._answer = AnswerPanel()
        self._brief = BriefPanel()
        self._practice = PracticePanel()
        self._conversation = ConversationPanel()
        self._devices = DevicePanel()
        self._status = StatusPanel()
        self._start = QPushButton("Начать встречу")
        self._stop = QPushButton("Завершить")
        self._text_tools = TextToolWindows(self)
        self._capture_shield = CaptureShield([self, *self._text_tools.windows()])
        self._hotkey = WindowHotkey(self)

        self.setCentralWidget(self._build_layout())
        self.statusBar().addPermanentWidget(self._status, 1)
        self.statusBar().showMessage(self._hotkey.status(), _HOTKEY_NOTICE_MS)
        self._connect_controls()
        self._connect_bridge()
        self._set_running(False)

    # -- layout ------------------------------------------------------------

    def _build_layout(self) -> QWidget:
        """Three columns, with the answer in the middle one.

        The answer is the only thing on screen that is read while somebody is
        waiting, and it is read out loud rather than glanced at. It therefore
        gets the middle column over the full height of the window, so the eyes
        rest at the centre of the screen instead of travelling to a corner for
        every reply. Everything else is arranged around it: what was said and
        the log on the left, the notes and the settings on the right.
        """
        left = self._build_conversation_column()
        right = self._build_side_column()
        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.addWidget(left)
        columns.addWidget(self._answer)
        columns.addWidget(right)
        # Equal flanks, and every pixel a wider window brings goes to the
        # middle: that is what keeps the answer in the centre of the screen
        # rather than merely between the other two. The width is taken from
        # whichever flank needs more, so neither is squeezed to achieve it.
        # The same floor on both, or a window narrow enough to squeeze them
        # squeezes only the one that can give, and the centre moves.
        flank = max(left.minimumSizeHint().width(), right.minimumSizeHint().width(), _MIN_FLANK)
        left.setMinimumWidth(flank)
        right.setMinimumWidth(flank)
        columns.setSizes([flank, 2 * flank, flank])
        columns.setStretchFactor(0, 0)
        columns.setStretchFactor(1, 1)
        columns.setStretchFactor(2, 0)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addLayout(self._build_session_controls())
        layout.addWidget(columns, stretch=1)
        return root

    def _build_session_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        controls.addWidget(self._start)
        controls.addWidget(self._stop)
        for button in self._text_tools.buttons():
            controls.addWidget(button)
        controls.addStretch(1)
        controls.addWidget(self._capture_shield)
        return controls

    def _build_conversation_column(self) -> QWidget:
        """What the other person said, and the record of the meeting under it."""
        column = QSplitter(Qt.Orientation.Vertical)
        column.addWidget(self._remote)
        column.addWidget(self._conversation)
        column.setStretchFactor(0, 2)
        column.setStretchFactor(1, 1)
        column.setSizes([430, 290])
        return column

    def _build_side_column(self) -> QWidget:
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._brief, stretch=1)
        layout.addWidget(self._practice)
        layout.addWidget(self._devices)
        return column

    # -- wiring ------------------------------------------------------------

    def _connect_controls(self) -> None:
        """User actions become intents on the bus."""
        self._start.clicked.connect(self._request_start)
        self._stop.clicked.connect(self._request_stop)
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
        self._text_tools.translation_requested.connect(self._request_text_translation)
        self._text_tools.analysis_requested.connect(self._request_text_analysis)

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
        bridge.text_desk.translated.connect(self._text_tools.show_translation)
        bridge.text_desk.analyzed.connect(self._text_tools.show_analysis)
        bridge.text_desk.failed.connect(self._text_tools.show_failure)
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

    def _request_text_translation(self, text: str) -> None:
        self._bus.publish(TextTranslationRequested(text=text))

    def _request_text_analysis(self, text: str) -> None:
        self._bus.publish(TextAnalysisRequested(text=text))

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

    def _on_conversation_cleared(self) -> None:
        self._conversation.clear()
        self._remote.clear()
        self._answer.clear()

    def _on_error(self, source: str, message: str) -> None:
        self.statusBar().showMessage(f"{source}: {message}", 8000)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        """Let the entry point shut the services down before the loop ends."""
        # Given back explicitly: a combination left registered is one no other
        # program can have until this process is gone.
        self._hotkey.remove()
        self.closed.emit()
        event.accept()
