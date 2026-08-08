"""Status strip: pipeline states, latency and service health.

Latency is the headline requirement of the project, so it is always on screen
rather than buried in a log.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from config import settings
from core.models.enums import PipelineId, PipelineState
from core.models.health import ServiceHealth, ServiceKind
from core.models.latency import PipelineStage

_PIPELINE_LABEL = {PipelineId.INBOUND: "Собеседник", PipelineId.OUTBOUND: "Суфлёр"}

_STATE_LABEL = {
    PipelineState.IDLE: "не запущен",
    PipelineState.STARTING: "запускается",
    PipelineState.RUNNING: "работает",
    PipelineState.DEGRADED: "ограниченно",
    PipelineState.STOPPING: "останавливается",
    PipelineState.STOPPED: "остановлен",
}

_SERVICE_LABEL = {
    ServiceKind.CAPTURE: "захват",
    ServiceKind.STT: "распознавание",
    ServiceKind.TRANSLATION: "перевод",
    ServiceKind.TTS: "синтез",
    ServiceKind.PLAYBACK: "воспроизведение",
}


class StatusPanel(QWidget):
    """One line describing how the application is doing."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pipelines = {
            pipeline: QLabel(f"{_PIPELINE_LABEL[pipeline]}: {_STATE_LABEL[PipelineState.IDLE]}")
            for pipeline in PipelineId
        }
        self._latency = QLabel("задержка: —")
        self._latency.setObjectName("latency")
        self._health = QLabel("все сервисы в норме")
        self._health.setObjectName("health")
        self._degraded: dict[ServiceKind, ServiceHealth] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        for label in self._pipelines.values():
            layout.addWidget(label)
        layout.addStretch(1)
        layout.addWidget(self._health)
        layout.addWidget(self._latency)

    def show_pipeline_state(self, pipeline: PipelineId, state: PipelineState) -> None:
        """Update one pipeline's state."""
        self._pipelines[pipeline].setText(f"{_PIPELINE_LABEL[pipeline]}: {_STATE_LABEL[state]}")

    def show_latency(self, stage: PipelineStage, elapsed_ms: float) -> None:
        """Only the end to end figure is worth a permanent slot."""
        if stage is not PipelineStage.END_TO_END:
            return
        self._latency.setText(f"задержка: {elapsed_ms / 1000:.2f} с")
        self._latency.setProperty("over", elapsed_ms > settings.TARGET_LATENCY_MS)
        _repolish(self._latency)

    def show_latency_exceeded(self, total_ms: float, slowest: PipelineStage) -> None:
        """Name the stage responsible for blowing the budget."""
        self._latency.setText(f"задержка: {total_ms / 1000:.2f} с ⚠ {slowest.value}")
        self._latency.setProperty("over", True)
        _repolish(self._latency)

    def show_service_health(self, service: ServiceKind, health: ServiceHealth, detail: str) -> None:
        """Keep a list of what is currently not fully working."""
        if health is ServiceHealth.HEALTHY:
            self._degraded.pop(service, None)
        else:
            self._degraded[service] = health
        self._health.setText(self._health_summary())
        self._health.setToolTip(detail)
        self._health.setProperty("degraded", bool(self._degraded))
        _repolish(self._health)

    def _health_summary(self) -> str:
        if not self._degraded:
            return "все сервисы в норме"
        names = ", ".join(_SERVICE_LABEL[service] for service in self._degraded)
        return f"ограничено: {names}"


def _repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
