"""Audio device registry.

Publishes what is available for the three roles and remembers what the user
picked. Enumeration failures degrade the application instead of stopping it:
without a microphone the prompter still works from typed input.
"""

from __future__ import annotations

import logging

from audio.backend import AudioBackend, AudioBackendError
from core.event_bus import EventBus, OverflowPolicy, Subscription
from core.events.audio import AudioDeviceSelected, AudioDevicesEnumerated
from core.events.system import ErrorOccurred, ServiceHealthChanged
from core.events.ui import DeviceSelectionRequested
from core.models.audio import AudioDeviceInfo
from core.models.enums import AudioDeviceRole
from core.models.health import ServiceHealth, ServiceKind

logger = logging.getLogger(__name__)


class DeviceRegistry:
    """Knows which device serves which role."""

    def __init__(self, bus: EventBus, backend: AudioBackend) -> None:
        self._bus = bus
        self._backend = backend
        self._devices: tuple[AudioDeviceInfo, ...] = ()
        self._selected: dict[AudioDeviceRole, AudioDeviceInfo] = {}
        self._subscription: Subscription | None = None

    # -- state -------------------------------------------------------------

    @property
    def devices(self) -> tuple[AudioDeviceInfo, ...]:
        """Everything found during the last enumeration."""
        return self._devices

    def selected(self, role: AudioDeviceRole) -> AudioDeviceInfo | None:
        """The device currently bound to a role, if any."""
        return self._selected.get(role)

    def for_role(self, role: AudioDeviceRole) -> tuple[AudioDeviceInfo, ...]:
        """Devices able to serve a role."""
        return tuple(device for device in self._devices if device.role is role)

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> bool:
        """Subscribe and publish the initial device list.

        Returns False when there is no usable audio system, so the caller can
        carry on without it rather than fail.
        """
        if self._subscription is None:
            self._subscription = self._bus.subscribe(
                DeviceSelectionRequested, self._on_selection, policy=OverflowPolicy.UNBOUNDED
            )
        return self.refresh()

    def stop(self) -> None:
        """Unsubscribe from the bus."""
        if self._subscription is not None:
            self._bus.unsubscribe(self._subscription)
            self._subscription = None

    def refresh(self) -> bool:
        """Re-enumerate devices. Returns False when the audio system is unusable."""
        try:
            self._devices = self._backend.devices()
        except AudioBackendError as error:
            self._report_unavailable(error)
            return False
        logger.info("Found %d audio device(s)", len(self._devices))
        self._bus.publish(AudioDevicesEnumerated(devices=self._devices))
        self._apply_defaults()
        self._bus.publish(
            ServiceHealthChanged(
                service=ServiceKind.CAPTURE,
                health=ServiceHealth.HEALTHY,
                detail=f"{len(self._devices)} device(s)",
            )
        )
        return True

    # -- selection ---------------------------------------------------------

    def _apply_defaults(self) -> None:
        """Pick the first device of each role the user has not chosen yet."""
        for role in AudioDeviceRole:
            if role in self._selected:
                continue
            candidates = self.for_role(role)
            if candidates:
                self._select(candidates[0], announce=True)

    async def _on_selection(self, event: DeviceSelectionRequested) -> None:
        if event.device.role is not event.role:
            logger.warning(
                "Device %r cannot serve the %s role", event.device.name, event.role.value
            )
            return
        self._select(event.device, announce=True)

    def _select(self, device: AudioDeviceInfo, *, announce: bool) -> None:
        self._selected[device.role] = device
        logger.info("Role %s bound to %r", device.role.value, device.name)
        if announce:
            self._bus.publish(AudioDeviceSelected(role=device.role, device=device))

    def _report_unavailable(self, error: AudioBackendError) -> None:
        """No audio system: say so and let the rest of the application run."""
        logger.warning("Audio devices unavailable: %s", error)
        self._devices = ()
        self._bus.publish(
            ServiceHealthChanged(
                service=ServiceKind.CAPTURE,
                health=ServiceHealth.UNAVAILABLE,
                detail=str(error),
            )
        )
        self._bus.publish(
            ErrorOccurred(source="audio devices", message=str(error), recoverable=True)
        )
