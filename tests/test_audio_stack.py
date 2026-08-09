"""The audio stack: a device chosen in the interface has to take effect."""

from __future__ import annotations

from app.audio_stack import AudioStack
from core.event_bus import EventBus
from core.events.base import PipelineId
from core.events.ui import DeviceSelectionRequested
from core.models.audio import AudioDeviceInfo
from core.models.enums import AudioDeviceRole
from tests.fake_audio import FakeAudioBackend, make_device


def two_of_each() -> tuple[AudioDeviceInfo, ...]:
    """A machine with a choice, which is the only case worth testing."""
    return tuple(
        make_device(role, name)
        for role in AudioDeviceRole
        for name in ("first", "second")
    )


async def started(bus: EventBus, *, microphone: bool = True) -> tuple[AudioStack, FakeAudioBackend]:
    backend = FakeAudioBackend(devices=two_of_each())
    stack = AudioStack(bus, backend, listening_to_microphone=microphone)
    stack.start()
    await bus.drain()
    return stack, backend


async def test_the_microphone_is_not_opened_unless_asked_for(bus: EventBus) -> None:
    """Its resting state is closed: open, it hears the user read a suggestion."""
    stack, _ = await started(bus, microphone=False)

    assert not stack.captures[PipelineId.OUTBOUND].is_running
    assert stack.captures[PipelineId.INBOUND].is_running, "the meeting is still listened to"
    stack.stop()


async def test_the_microphone_can_be_switched_on_and_off(bus: EventBus) -> None:
    from core.events.ui import MicrophoneMuteToggled

    stack, _ = await started(bus, microphone=False)

    bus.publish(MicrophoneMuteToggled(muted=False))
    await bus.drain()
    listening = stack.captures[PipelineId.OUTBOUND].is_running

    bus.publish(MicrophoneMuteToggled(muted=True))
    await bus.drain()

    assert listening
    assert not stack.captures[PipelineId.OUTBOUND].is_running
    stack.stop()


async def test_picking_a_microphone_does_not_start_listening(bus: EventBus) -> None:
    """Choosing which one to use is not the same as agreeing to be heard."""
    stack, _ = await started(bus, microphone=False)
    wanted = the_other(stack, AudioDeviceRole.MICROPHONE)

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=wanted))
    await bus.drain()

    assert not stack.captures[PipelineId.OUTBOUND].is_running
    stack.stop()


def the_other(stack: AudioStack, role: AudioDeviceRole) -> AudioDeviceInfo:
    """The device of that role which is not the one currently open."""
    current = stack.registry.selected(role)
    return next(device for device in stack.registry.for_role(role) if device != current)


async def test_choosing_a_microphone_reopens_the_capture(bus: EventBus) -> None:
    """Remembering the choice is not enough; the audio must come from it."""
    stack, _ = await started(bus)
    wanted = the_other(stack, AudioDeviceRole.MICROPHONE)

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=wanted))
    await bus.drain()

    assert stack.captures[PipelineId.OUTBOUND].device == wanted
    assert stack.captures[PipelineId.OUTBOUND].is_running
    stack.stop()


async def test_choosing_a_loopback_leaves_the_other_pipeline_alone(bus: EventBus) -> None:
    stack, _ = await started(bus)
    microphone = stack.captures[PipelineId.OUTBOUND].device
    wanted = the_other(stack, AudioDeviceRole.SYSTEM_LOOPBACK)

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.SYSTEM_LOOPBACK, device=wanted))
    await bus.drain()

    assert stack.captures[PipelineId.INBOUND].device == wanted
    assert stack.captures[PipelineId.OUTBOUND].device == microphone
    stack.stop()


async def test_choosing_headphones_reopens_playback(bus: EventBus) -> None:
    """Leaving the prompter in the room speakers is the failure this prevents."""
    stack, _ = await started(bus)
    wanted = the_other(stack, AudioDeviceRole.MONITOR_OUTPUT)

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MONITOR_OUTPUT, device=wanted))
    await bus.drain()

    assert stack.playback.device == wanted
    assert stack.playback.is_running
    stack.stop()


async def test_choosing_the_device_already_open_reopens_nothing(bus: EventBus) -> None:
    """The defaults announce themselves at start-up; that must not churn devices."""
    stack, backend = await started(bus)
    opened = len(backend.captures)
    current = stack.registry.selected(AudioDeviceRole.MICROPHONE)
    assert current is not None

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=current))
    await bus.drain()

    assert len(backend.captures) == opened
    stack.stop()


async def test_a_stopped_stack_stops_following_the_interface(bus: EventBus) -> None:
    stack, backend = await started(bus)
    wanted = the_other(stack, AudioDeviceRole.MICROPHONE)
    stack.stop()
    opened = len(backend.captures)

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=wanted))
    await bus.drain()

    assert len(backend.captures) == opened
    assert not stack.captures[PipelineId.OUTBOUND].is_running
