from typing import Optional

from PySide6.QtBluetooth import QBluetoothDeviceInfo
from PySide6.QtCore import Signal, Slot

from src.bluetooth.r10_device import R10Device
from src.device_launch_monitor_bluetooth_base import DeviceLaunchMonitorBluetoothBase


class DeviceLaunchMonitorBluetoothR10(DeviceLaunchMonitorBluetoothBase):
    simulator_shot = Signal(object)


    def __init__(self, main_window):
        device_names = [main_window.settings.r10_bluetooth['device_name']]
        DeviceLaunchMonitorBluetoothBase.__init__(self, main_window=main_window, device_names=device_names)
        self._device: Optional[R10Device] = None
        self.simulator_shot.connect(main_window.gspro_connection.send_shot_worker.run)

    def _connect_shot_signal(self):
        self._device.shot.connect(self._forward_when_selected)

    @Slot(object)
    def _forward_when_selected(self, ball_data):
        capture = self.main_window.phone_capture
        if capture is None or capture.trigger_source != "camera":
            self.simulator_shot.emit(ball_data)

    def device_found(self, device: QBluetoothDeviceInfo) -> None:
        super().device_found(device)
        if self._device is not None:
            self._device.disconnect_device()
            self._device.shutdown()
            self._device = None
        self._device = R10Device(device)
        self._setup_device_signals()
        self._device.reference_shot.connect(self.main_window.capture_r10_shot)
        # Schläger gilt auch, wenn der R10 erst nach der Auswahl verbunden wird (Putter: R10 zählt nicht)
        self._device.club_selected(self.main_window.gspro_connection.current_club)
        self._device.connect_device()

    @property
    def start_message(self) -> str:
        return 'Before starting Bluetooth connection ensure your launch monitor is turned on and paired.'
