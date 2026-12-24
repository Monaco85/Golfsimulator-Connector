"""Bluetooth-Verbindung zum Golfsensor (ESP32 am Schläger), unabhängig vom gewählten Launch Monitor.

Der Sensor schickt Schläge als Open-Connect-JSON in Stücken und bekommt die Schlägerwahl des Simulators.
Der R10 läuft gleichzeitig weiter.

Alles Bluetooth läuft in einem eigenen Thread: Qt wartet unter Windows beim Einlesen der Dienste ohne Zeitlimit auf
das System. Im Hauptthread fror dabei das ganze Programm ein.
"""
import codecs
import json
import logging
import math

from PySide6.QtBluetooth import (QBluetoothDeviceDiscoveryAgent, QBluetoothUuid, QLowEnergyController,
                                 QLowEnergyService)
from PySide6.QtCore import QByteArray, QObject, QThread, QTimer, QUuid, Signal, Slot

from src.phone_capture import club_code

NAME = "Golfsensor"
# Wie in golfsensor/funk.h
SERVICE, FROM_SENSOR, TO_SENSOR = (QBluetoothUuid(QUuid(f"{{7c1f000{n}-5a2e-4d0b-9c36-60f5a1e0c0de}}"))
                                    for n in (1, 2, 3))
CLUBS = ("DR", "W3", "W5", "H3", "H4", "I4", "I5", "I6", "I7", "I8", "I9", "PW", "GW", "SW", "LW")  # wie in golfsensor/schwungkern.h
MAX_BUFFER = 16384
SEARCH_MS = 120000    # danach nur auf Knopfdruck weitersuchen: Dauersuche kann unter Windows den R10 stören
CONNECT_MS = 20000    # so lange darf der Verbindungsaufbau dauern
RETRY_MS = 5000
SETTLE_MS = 250        # Pause zwischen den Schritten, wie beim R10
CHUNK = 20            # passt immer in ein Bluetooth-Paket
CLOSE_MS = 2000       # so lange wartet das Programm beim Ausschalten auf den Bluetooth-Thread
STUCK = []            # hängende Threads: Qt bricht das Programm ab, wenn ein laufender QThread gelöscht wird


def number(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def read_shot(message):
    """Open-Connect-Nachricht -> Messwerte des Sensors in den Namen des Connectors. None: kein Schlag."""
    options = message.get("ShotDataOptions")
    if not isinstance(options, dict) or options.get("IsHeartBeat") or not options.get("ContainsBallData"):
        return None
    ball, club, extra = message.get("BallData"), message.get("ClubData"), message.get("Sensor")
    extra = extra if isinstance(extra, dict) else {}
    # Der von Hand eingestellte Tempofaktor wird herausgerechnet, sonst verschiebt jede Änderung alles Gelernte
    factor = number(extra, "Factor") or 1.0
    shot = {
        "club_speed": number(club, "Speed"), "path": number(club, "Path"),
        "face_to_target": number(club, "FaceToTarget"), "angle_of_attack": number(club, "AngleOfAttack"),
        "dyn_loft": number(club, "Loft"), "closure": number(club, "ClosureRate"), "speed": number(ball, "Speed"),
        "vla": number(ball, "VLA"), "hla": number(ball, "HLA"), "total_spin": number(ball, "TotalSpin"),
        "spin_axis": number(ball, "SpinAxis"),
    }
    if any(value is None for value in shot.values()) or shot["speed"] <= 0 or not 0.5 <= factor <= 1.5:
        return None
    for key in ("club_speed", "speed", "total_spin"):
        shot[key] = round(shot[key] / factor, 2)
    shot["club"] = club_code(extra.get("Club"))
    shot["saturated"], shot["no_ball"] = extra.get("Saturated") is True, extra.get("NoBall") is True
    return shot


def read_ready(message):
    """Bereitschaft aus einem Lebenszeichen. None: kein Lebenszeichen."""
    options = message.get("ShotDataOptions")
    return options.get("LaunchMonitorIsReady") is True if isinstance(options, dict) and options.get("IsHeartBeat") else None


def split_messages(text):
    """Vollständige JSON-Objekte und der unfertige Rest."""
    decoder, messages = json.JSONDecoder(), []
    while True:
        start = text.find("{")
        if start < 0:
            return messages, ""
        text = text[start:]
        try:
            message, end = decoder.raw_decode(text)
        except ValueError:
            return messages, text
        messages.append(message)
        text = text[end:]


class GolfSensor(QObject):
    """Nach start_thread() von außen nur noch über die …_wanted-Signale und shutdown() bedienen."""
    shot = Signal(dict)
    state = Signal(bool, str)  # verbunden, Meldung
    ready = Signal(bool)       # Schläger steht ruhig in der Ansprechposition
    info = Signal(dict)        # Zustand und Einstellungen des Sensors
    search_wanted, command_wanted, club_wanted, close_wanted = Signal(), Signal(str), Signal(object), Signal()

    def __init__(self):
        super().__init__()
        self.player = self.device = self.controller = self.service = self.worker_thread = None
        self.connected = self.closed = False
        self.search_wanted.connect(self.search)
        self.command_wanted.connect(self.command)
        self.club_wanted.connect(self.club_selected)
        self.close_wanted.connect(self.close)

    def start_thread(self):
        self.worker_thread = QThread()
        self.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.setup)
        self.worker_thread.finished.connect(self.deleteLater)
        self.worker_thread.start()

    def shutdown(self):
        """Vom Hauptthread aus beenden, ohne auf einen hängenden Bluetooth-Aufruf endlos zu warten."""
        self.closed = True
        self.close_wanted.emit()
        thread = self.worker_thread
        if thread is None:
            self.deleteLater()
            return
        if not thread.wait(CLOSE_MS):
            logging.debug("Golfsensor: Bluetooth-Thread hängt und wird zurückgelassen")
            STUCK.append((self, thread))

    @Slot()
    def setup(self):
        """Läuft im eigenen Thread, damit Suche und Zeitgeber dort entstehen."""
        self.agent = QBluetoothDeviceDiscoveryAgent(self)
        self.agent.deviceDiscovered.connect(self.found)
        self.agent.errorOccurred.connect(self.search_failed)
        self.agent.finished.connect(self.search_round_finished)
        self.search_timer, self.connect_timer, self.retry_timer = (QTimer(self, singleShot=True) for _ in range(3))
        self.search_timer.timeout.connect(self.not_found)
        self.connect_timer.timeout.connect(lambda: self.lost("Zeit abgelaufen"))
        self.retry_timer.timeout.connect(self.connect_device)

    # ------------------------------------------------------------------ Suchen

    @Slot()
    def search(self):
        if self.closed or self.controller or self.search_timer.isActive():
            return
        self.retry_timer.stop()
        self.device = None
        self.search_timer.start(SEARCH_MS)
        self.state.emit(False, "Sucht den Sensor …")
        self.agent.start(QBluetoothDeviceDiscoveryAgent.DiscoveryMethod.LowEnergyMethod)

    def stop_search(self):
        self.search_timer.stop()
        if self.agent.isActive():
            self.agent.stop()

    def found(self, device):
        if self.search_timer.isActive() and (device.name() == NAME or SERVICE in device.serviceUuids()):
            self.stop_search()
            self.device = device
            self.connect_device()

    def search_round_finished(self):
        if self.search_timer.isActive():
            self.agent.start(QBluetoothDeviceDiscoveryAgent.DiscoveryMethod.LowEnergyMethod)

    def search_failed(self, error):
        self.stop_search()
        logging.debug(f"Golfsensor: Suche fehlgeschlagen {error}")
        self.state.emit(False, f"Bluetooth-Suche nicht möglich: {self.agent.errorString()}")

    def not_found(self):
        self.stop_search()
        self.state.emit(False, "Nicht gefunden. Sensor einschalten, bewegen und „Neu suchen“ drücken")

    # ------------------------------------------------------------------ Verbinden

    def connect_device(self):
        if self.closed or self.controller or self.device is None:
            return
        self.state.emit(False, "Verbindet …")
        controller = self.controller = QLowEnergyController.createCentral(self.device, self)
        controller.connected.connect(lambda: QTimer.singleShot(SETTLE_MS, self.discover_services))
        controller.discoveryFinished.connect(self.open_service)
        controller.errorOccurred.connect(lambda error: self.lost(str(error)))
        controller.disconnected.connect(lambda: self.lost("getrennt"))
        self.connect_timer.start(CONNECT_MS)
        controller.connectToDevice()

    def discover_services(self):
        if self.controller and self.controller.state() == QLowEnergyController.ControllerState.ConnectedState:
            self.controller.discoverServices()

    def open_service(self):
        service = self.service = self.controller.createServiceObject(SERVICE, self.controller) if self.controller else None
        if service is None:
            self.lost("Dienst fehlt")
            return
        service.stateChanged.connect(self.subscribe)
        service.descriptorWritten.connect(self.subscribed)
        service.characteristicChanged.connect(lambda _, data: self.receive(bytes(data)))
        QTimer.singleShot(SETTLE_MS, lambda: self.service is service and service.discoverDetails())

    def subscribe(self, state):
        if state != QLowEnergyService.ServiceState.RemoteServiceDiscovered or self.service is None:
            return
        descriptor = self.service.characteristic(FROM_SENSOR).descriptor(
            QBluetoothUuid.DescriptorType.ClientCharacteristicConfiguration)
        if descriptor.isValid():
            self.service.writeDescriptor(descriptor, QByteArray.fromHex(b"0100"))
        else:
            self.lost("Kennung fehlt")

    def subscribed(self, *_):
        if self.connected or self.service is None:
            return
        self.connect_timer.stop()
        self.connected, self.buffer = True, ""
        # Umlaute können auf zwei Stücke verteilt ankommen
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.state.emit(True, NAME)
        self.command("status")
        self.club_selected(self.player)

    def lost(self, reason):
        """Verbindung weg oder nicht zustande gekommen: aufräumen und zum bekannten Sensor neu verbinden."""
        if self.controller is None:
            return
        logging.debug(f"Golfsensor: {reason}")
        self.drop()
        if not self.closed:
            self.state.emit(False, "Wartet auf den Sensor. Schläft er, den Schläger bewegen")
            self.retry_timer.start(RETRY_MS)

    def drop(self):
        controller, self.controller, self.service, self.connected = self.controller, None, None, False
        self.connect_timer.stop()
        if controller:
            controller.disconnectFromDevice()
            controller.deleteLater()

    # ------------------------------------------------------------------ Nachrichten

    def receive(self, data):
        messages, self.buffer = split_messages(self.buffer + self.decoder.decode(data))
        if len(self.buffer) > MAX_BUFFER:
            self.buffer = ""
        for message in messages:
            if (ready := read_ready(message)) is not None:
                if isinstance(message.get("Sensor"), dict):
                    self.info.emit(message["Sensor"])
                self.ready.emit(ready)
            elif shot := read_shot(message):
                self.shot.emit(shot)

    def send(self, message):
        if not self.connected:
            return
        characteristic = self.service.characteristic(TO_SENSOR)
        data = json.dumps(message).encode("utf-8")
        for start in range(0, len(data), CHUNK):
            self.service.writeCharacteristic(characteristic, QByteArray(data[start:start + CHUNK]))

    @Slot(str)
    def command(self, text):
        self.send({"Golf": text})

    @Slot(object)
    def club_selected(self, club_data):
        self.player = club_data
        if club_data:
            player = club_data["Player"]
            self.send({"Code": 201, "Player": {"Handed": player.get("Handed", "RH"), "Club": player["Club"]}})

    @Slot()
    def close(self):
        self.closed = True
        self.stop_search()
        self.retry_timer.stop()
        self.drop()
        if self.worker_thread:  # erst nach dem Aufräumen, sonst bliebe close() ungelesen liegen
            self.worker_thread.quit()
