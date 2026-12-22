from typing import Optional

from PySide6.QtBluetooth import QBluetoothDeviceInfo

from src.bluetooth.r10_device import R10Device
from src.device_launch_monitor_bluetooth_base import DeviceLaunchMonitorBluetoothBase


class DeviceLaunchMonitorBluetoothR10(DeviceLaunchMonitorBluetoothBase):

    def __init__(self, main_window):
        device_names = [main_window.settings.r10_bluetooth['device_name']]
        DeviceLaunchMonitorBluetoothBase.__init__(self, main_window=main_window, device_names=device_names)
        self._device: Optional[R10Device] = None

    def _connect_shot_signal(self):
        self._device.shot.connect(self.main_window.forward_r10_shot)

    def device_found(self, device: QBluetoothDeviceInfo) -> None:
        super().device_found(device)
        if self._device is not None:
            self._device.disconnect_device()
            self._device.shutdown()
            self._device = None
        self._device = R10Device(device)
        self._setup_device_signals()
        self._device.reference_shot.connect(self.main_window.capture_r10_shot)
        self._device.launch_monitor_event.connect(self.main_window.sensor_page.r10_state)
        self._device.disconnected.connect(lambda *_: self.main_window.sensor_page.r10_state(""))
        self._device.error.connect(lambda *_: self.main_window.sensor_page.r10_state(""))
        # Schläger gilt auch, wenn der R10 erst nach der Auswahl verbunden wird (Putter: R10 zählt nicht)
        self._device.club_selected(self.main_window.gspro_connection.current_club)
        self._device.connect_device()

    @property
    def start_message(self) -> str:
        return 'Before starting Bluetooth connection ensure your launch monitor is turned on and paired.'
