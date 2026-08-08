"""Audio device selection for the three roles.

There is deliberately no output towards the meeting: the only playback target
is the user's headphones.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import partial

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QGroupBox, QWidget

from core.models.audio import AudioDeviceInfo
from core.models.enums import AudioDeviceRole

_ROLE_LABEL = {
    AudioDeviceRole.MICROPHONE: "Ваш микрофон",
    AudioDeviceRole.SYSTEM_LOOPBACK: "Звук встречи",
    AudioDeviceRole.MONITOR_OUTPUT: "Ваши наушники",
}

_EMPTY = "устройства появятся после подключения захвата звука"


class DevicePanel(QGroupBox):
    """One combo box per audio role."""

    device_selected = Signal(object, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Аудиоустройства", parent)
        self._boxes: dict[AudioDeviceRole, QComboBox] = {}
        layout = QFormLayout(self)
        for role in AudioDeviceRole:
            box = QComboBox()
            box.setEnabled(False)
            box.addItem(_EMPTY, None)
            box.activated.connect(partial(self._on_activated, role))
            self._boxes[role] = box
            layout.addRow(_ROLE_LABEL[role], box)

    def show_devices(self, devices: Iterable[AudioDeviceInfo]) -> None:
        """Fill each role with the devices that can serve it."""
        by_role: dict[AudioDeviceRole, list[AudioDeviceInfo]] = {role: [] for role in _ROLE_LABEL}
        for device in devices:
            by_role[device.role].append(device)
        for role, box in self._boxes.items():
            self._fill(box, by_role[role])

    @staticmethod
    def _fill(box: QComboBox, devices: list[AudioDeviceInfo]) -> None:
        box.clear()
        if not devices:
            box.addItem(_EMPTY, None)
            box.setEnabled(False)
            return
        for device in devices:
            box.addItem(device.name, device)
        box.setEnabled(True)

    def _on_activated(self, role: AudioDeviceRole, _index: int) -> None:
        """The user picked a device for one of the roles."""
        device = self._boxes[role].currentData()
        if isinstance(device, AudioDeviceInfo):
            self.device_selected.emit(role, device)
