"""Tempo control for the voice prompter.

The user repeats the phrase out loud after hearing it, so being able to slow the
voice down is the point of the control rather than a nicety.

Qt sliders count in whole numbers, so the widget works in steps and converts;
keeping that conversion here is what stops it from being repeated in the panel.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from config import settings


def _to_steps(speed: float) -> int:
    return round(speed / settings.PROMPTER_SPEED_STEP)


class SpeedControl(QWidget):
    """A slider setting how fast the prompter speaks."""

    speed_changed = Signal(float)
    """Emitted only when the user moves the slider, never on a redisplay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._caption = QLabel("темп")
        self._caption.setObjectName("caption")

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(
            _to_steps(settings.PROMPTER_MIN_SPEED), _to_steps(settings.PROMPTER_MAX_SPEED)
        )
        self._slider.setSingleStep(1)
        self._slider.setPageStep(2)
        self._slider.setFixedWidth(120)
        self._slider.setToolTip("Скорость произношения подсказки. Применится к следующей фразе.")
        self._slider.valueChanged.connect(self._on_moved)

        self._value = QLabel()
        self._value.setObjectName("caption")
        self._value.setMinimumWidth(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._caption)
        layout.addWidget(self._slider)
        layout.addWidget(self._value)
        self.set_speed(settings.PROMPTER_SPEED)

    @property
    def speed(self) -> float:
        """The tempo currently shown."""
        return self._slider.value() * settings.PROMPTER_SPEED_STEP

    def set_speed(self, speed: float) -> None:
        """Show a tempo that was decided elsewhere, without asking for it again."""
        self._slider.blockSignals(True)
        self._slider.setValue(_to_steps(speed))
        self._slider.blockSignals(False)
        self._show(self.speed)

    def _on_moved(self, steps: int) -> None:
        speed = steps * settings.PROMPTER_SPEED_STEP
        self._show(speed)
        self.speed_changed.emit(speed)

    def _show(self, speed: float) -> None:
        self._value.setText(f"{speed:.2f}×")
