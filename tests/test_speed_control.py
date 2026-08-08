"""The tempo slider: whole steps on screen, a float on the bus."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QSlider

from config import settings
from tests.conftest import SignalSpy
from ui.widgets.speed_control import SpeedControl


@pytest.fixture
def control(qt_app: object) -> SpeedControl:
    """A slider on the offscreen platform."""
    return SpeedControl()


def test_it_starts_at_the_configured_tempo(control: SpeedControl) -> None:
    assert control.speed == pytest.approx(settings.PROMPTER_SPEED)


def test_the_slider_cannot_leave_the_usable_range(control: SpeedControl) -> None:
    """Clamping also happens in the session; the user should not meet it."""
    control.set_speed(settings.PROMPTER_MAX_SPEED + 10.0)
    assert control.speed == pytest.approx(settings.PROMPTER_MAX_SPEED)

    control.set_speed(0.0)
    assert control.speed == pytest.approx(settings.PROMPTER_MIN_SPEED)


@pytest.mark.parametrize("speed", [0.5, 0.75, 1.0, 1.25, 1.5])
def test_a_tempo_survives_the_trip_through_whole_steps(
    control: SpeedControl, speed: float
) -> None:
    control.set_speed(speed)
    assert control.speed == pytest.approx(speed)


def test_showing_a_tempo_does_not_ask_for_it_again(control: SpeedControl) -> None:
    """Otherwise the applied tempo would bounce back as a new request forever."""
    spy = SignalSpy()
    control.speed_changed.connect(spy)

    control.set_speed(0.8)

    assert not spy.calls


def test_moving_the_slider_asks_for_the_new_tempo(control: SpeedControl) -> None:
    spy = SignalSpy()
    control.speed_changed.connect(spy)

    # Driven through the real widget, because the signal it emits is the point.
    slider = control.findChild(QSlider)
    assert slider is not None
    slider.setValue(round(1.2 / settings.PROMPTER_SPEED_STEP))

    assert spy.last == (pytest.approx(1.2),)
    assert control.speed == pytest.approx(1.2)
