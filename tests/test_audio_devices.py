"""Device registry: roles, defaults and degradation when there is no audio."""

from __future__ import annotations

from audio.devices import DeviceRegistry
from core.event_bus import EventBus
from core.events.audio import AudioDeviceSelected, AudioDevicesEnumerated
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.events.ui import DeviceSelectionRequested
from core.models.enums import AudioDeviceRole
from core.models.health import ServiceHealth
from tests.conftest import record_all
from tests.fake_audio import FakeAudioBackend, make_device


async def test_devices_are_published_for_the_interface(bus: EventBus) -> None:
    listener = record_all(bus)
    registry = DeviceRegistry(bus, FakeAudioBackend())
    registry.start()
    await bus.drain()

    published = listener.of(AudioDevicesEnumerated)
    assert len(published) == 1
    assert len(published[0].devices) == 3  # type: ignore[attr-defined]


async def test_each_role_gets_a_default(bus: EventBus) -> None:
    registry = DeviceRegistry(bus, FakeAudioBackend())
    registry.start()
    await bus.drain()

    for role in AudioDeviceRole:
        selected = registry.selected(role)
        assert selected is not None
        assert selected.role is role


async def test_defaults_are_announced(bus: EventBus) -> None:
    listener = record_all(bus)
    registry = DeviceRegistry(bus, FakeAudioBackend())
    registry.start()
    await bus.drain()

    roles = {event.role for event in listener.of(AudioDeviceSelected)}  # type: ignore[attr-defined]
    assert roles == set(AudioDeviceRole)


async def test_the_user_can_choose_another_device(bus: EventBus) -> None:
    chosen = make_device(AudioDeviceRole.MICROPHONE, "headset")
    backend = FakeAudioBackend(
        devices=(make_device(AudioDeviceRole.MICROPHONE, "built-in"), chosen)
    )
    registry = DeviceRegistry(bus, backend)
    registry.start()
    await bus.drain()

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=chosen))
    await bus.drain()

    assert registry.selected(AudioDeviceRole.MICROPHONE) == chosen


async def test_a_device_cannot_be_bound_to_the_wrong_role(bus: EventBus) -> None:
    """The headphones must never end up feeding the microphone role."""
    backend = FakeAudioBackend()
    registry = DeviceRegistry(bus, backend)
    registry.start()
    await bus.drain()
    before = registry.selected(AudioDeviceRole.MICROPHONE)

    headphones = make_device(AudioDeviceRole.MONITOR_OUTPUT)
    bus.publish(
        DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=headphones)
    )
    await bus.drain()

    assert registry.selected(AudioDeviceRole.MICROPHONE) == before


async def test_for_role_filters_the_list(bus: EventBus) -> None:
    backend = FakeAudioBackend(
        devices=(
            make_device(AudioDeviceRole.MICROPHONE, "a"),
            make_device(AudioDeviceRole.MICROPHONE, "b"),
            make_device(AudioDeviceRole.MONITOR_OUTPUT, "c"),
        )
    )
    registry = DeviceRegistry(bus, backend)
    registry.start()
    await bus.drain()

    assert len(registry.for_role(AudioDeviceRole.MICROPHONE)) == 2
    assert registry.for_role(AudioDeviceRole.SYSTEM_LOOPBACK) == ()


async def test_no_audio_system_degrades_instead_of_failing(bus: EventBus) -> None:
    """Without sound the application must still run on typed input."""
    listener = record_all(bus)
    registry = DeviceRegistry(bus, FakeAudioBackend(fail_enumeration=True))

    assert registry.start() is False
    await bus.drain()

    health = listener.of(ServiceHealthChanged)
    assert health and health[-1].health is ServiceHealth.UNAVAILABLE  # type: ignore[attr-defined]
    assert listener.count(ErrorOccurred) == 1
    assert registry.devices == ()


async def test_stop_unsubscribes(bus: EventBus) -> None:
    chosen = make_device(AudioDeviceRole.MICROPHONE, "headset")
    backend = FakeAudioBackend(
        devices=(make_device(AudioDeviceRole.MICROPHONE, "built-in"), chosen)
    )
    registry = DeviceRegistry(bus, backend)
    registry.start()
    await bus.drain()
    before = registry.selected(AudioDeviceRole.MICROPHONE)
    registry.stop()

    bus.publish(DeviceSelectionRequested(role=AudioDeviceRole.MICROPHONE, device=chosen))
    await bus.drain()

    assert registry.selected(AudioDeviceRole.MICROPHONE) == before
