"""Bluetooth-Verbindung zum Golfsensor (ESP32 am Schläger), unabhängig vom gewählten Launch Monitor.

Der Sensor schickt Schläge als Open-Connect-JSON in Stücken und bekommt die Schlägerwahl des Simulators.
Der R10 läuft gleichzeitig weiter.

Alles Bluetooth läuft in einem eigenen Thread: Qt wartet unter Windows beim Einlesen der Dienste ohne Zeitlimit auf
das System. Im Hauptthread fror dabei das ganze Programm ein.
"""
import base64
import codecs
import json
import logging
import math
import re
import zlib
from collections import deque
from datetime import datetime

from PySide6.QtBluetooth import (QBluetoothDeviceDiscoveryAgent, QBluetoothUuid, QLowEnergyController,
                                 QLowEnergyService)
from PySide6.QtCore import QByteArray, QObject, QThread, QTimer, QUuid, Signal, Slot

from src.phone_capture import club_code
from src.sensor_raw import SAMPLE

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
UPLOAD_MS = 20000     # so lange darf beim Firmware-Update nichts vorangehen
ANSWER_MS = 6000      # so lange darf der Sensor auf den Update-Befehl nicht antworten
UPLOAD_TRIES = 8      # so oft hintereinander darf der Funk beim Firmware-Update abreißen, ohne dass es weitergeht
RAW_MS, RAW_TRIES = 2000, 5  # so lange und so oft wird auf ein Stück Rohdaten gewartet
MAX_RAW = 5000        # Proben je Schwung
CLOSE_MS = 2000       # so lange wartet das Programm beim Ausschalten auf den Bluetooth-Thread
STUCK = []            # hängende Threads: Qt bricht das Programm ab, wenn ein laufender QThread gelöscht wird


def number(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def vector(data, key):
    value = data.get(key)
    return [float(v) for v in value] if isinstance(value, list) and len(value) == 3 and all(
        type(v) in (int, float) and math.isfinite(v) for v in value) else None


def raw_details(message, count):
    """Einbaulage, Gyro-Nullpunkt und Treffer zu den Rohdaten, damit die Driving Range so rechnet wie der Sensor. Leer bei alter Firmware."""
    details = {name: vector(message, key) for name, key in
               (("schaft", "Shaft"), ("ziel", "Target"), ("oben", "Up"), ("nullpunkt", "Zero"))}
    if None in details.values() or not any(details["schaft"]):
        return {}
    hit = message.get("Hit")
    return {**details, "treffer": hit if type(hit) is int and 0 < hit < count else None}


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
    shot["saturated_ms"] = number(extra, "SaturatedMs")  # None: ältere Firmware
    return shot


def read_ready(message):
    """Bereitschaft aus einem Lebenszeichen. None: kein Lebenszeichen."""
    options = message.get("ShotDataOptions")
    return options.get("LaunchMonitorIsReady") is True if isinstance(options, dict) and options.get("IsHeartBeat") else None


def read_firmware(data):
    """Stand einer Firmware-Datei, z. B. „Dec 26 2026 14:03:11“. ValueError, wenn sie nicht auf den Sensor darf.

    Der Sensor ist eingeklebt: Eine Firmware ohne Funk-Update ließe sich nicht mehr ersetzen."""
    if len(data) < 48 or data[0] != 0xE9 or data[32:36] != b"\x32\x54\xcd\xab":
        raise ValueError("Das ist keine Firmware-Datei. Richtig ist „golfsensor.ino.bin“, nicht „bootloader“ oder „merged“.")
    if int.from_bytes(data[12:14], "little") != 5:
        raise ValueError("Diese Firmware ist für einen anderen Chip, der Sensor hat einen ESP32-C3.")
    if len(data) > 0x140000:
        raise ValueError("Die Firmware ist zu groß für den Sensor.")
    stand = re.search(rb"GOLFSENSOR-UPDATE-1 (\w{3} [ \d]\d \d{4} \d\d:\d\d:\d\d)", data)
    if not stand:
        raise ValueError("Das ist keine Golfsensor-Firmware mit Funk-Update. Danach wäre der Sensor nur noch per USB erreichbar.")
    return stand[1].decode("ascii")


def firmware_time(stand):
    """„Dec 26 2026 14:03:11“ als Zeitpunkt zum Vergleichen, unabhängig von der Sprache des PCs. None: unlesbar."""
    try:
        month, day, year, clock = stand.split()
        number = "JanFebMarAprMayJunJulAugSepOctNovDec".index(month) // 3 + 1
        return datetime(int(year), number, int(day), *map(int, clock.split(":")))
    except (AttributeError, TypeError, ValueError):
        return None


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
    update = Signal(str, str)  # Firmware-Update: läuft (Prozent), wartet, neustart, fehler (Grund)
    missed = Signal(str)       # schneller Schwung, der nicht gezählt wurde, mit Grund
    raw = Signal(dict)         # Rohdaten eines Schwungs
    search_wanted, command_wanted, club_wanted, close_wanted = Signal(), Signal(str), Signal(object), Signal()
    update_wanted = Signal(object)  # Inhalt der Firmware-Datei

    def __init__(self):
        super().__init__()
        self.player = self.device = self.controller = self.service = self.worker_thread = None
        self.connected = self.closed = False
        self.image, self.block, self.sent, self.percent = None, None, 0, -1  # laufendes Firmware-Update
        self.version, self.before, self.running, self.tries, self.resuming = "", "", "", 0, False
        self.waiting = deque()     # Stücke, die noch raus müssen. Das erste ist unterwegs und noch nicht bestätigt
        self.swing, self.raw_tries = None, 0  # Schwung, dessen Rohdaten gerade geholt werden
        self.search_wanted.connect(self.search)
        self.command_wanted.connect(self.command)
        self.club_wanted.connect(self.club_selected)
        self.close_wanted.connect(self.close)
        self.update_wanted.connect(self.start_update)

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
        self.search_timer, self.connect_timer, self.retry_timer, self.update_timer, self.raw_timer = (
            QTimer(self, singleShot=True) for _ in range(5))
        self.search_timer.timeout.connect(self.not_found)
        self.connect_timer.timeout.connect(lambda: self.lost("Zeit abgelaufen"))
        self.retry_timer.timeout.connect(self.connect_device)
        self.raw_timer.timeout.connect(self.raw_missing)
        self.update_timer.timeout.connect(lambda: self.lost("Der Sensor antwortet nicht mehr"))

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
        service.characteristicWritten.connect(lambda _, data: self.written(bytes(data)))
        service.errorOccurred.connect(self.service_failed)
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
        self.waiting.clear()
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
        if self.image is not None:
            self.tries += 1
            if self.sent >= len(self.image):  # Sensor startet neu. Welche Firmware dann läuft, meldet er selbst
                self.end_update("neustart")
            elif self.tries > UPLOAD_TRIES:
                self.end_update("fehler", "Die Funkverbindung reißt immer wieder ab")
            else:
                self.update_timer.stop()
                self.block, self.resuming = None, True
                self.update.emit("wartet", str(max(self.percent, 0)))
        self.drop()
        if not self.closed:
            self.state.emit(False, "Wartet auf den Sensor. Schläft er, den Schläger bewegen")
            self.retry_timer.start(RETRY_MS)

    def drop(self):
        controller, self.controller, self.service, self.connected = self.controller, None, None, False
        self.connect_timer.stop()
        self.raw_timer.stop()
        self.swing = None
        if controller:
            controller.disconnectFromDevice()
            controller.deleteLater()

    # ------------------------------------------------------------------ Nachrichten

    def receive(self, data):
        messages, self.buffer = split_messages(self.buffer + self.decoder.decode(data))
        if len(self.buffer) > MAX_BUFFER:
            self.buffer = ""
        for message in messages:
            if isinstance(message.get("Update"), dict):
                self.update_message(message["Update"])
            elif isinstance(message.get("Raw"), dict):
                self.raw_message(message["Raw"])
            elif (ready := read_ready(message)) is not None:
                if isinstance(message.get("Sensor"), dict):
                    self.running = message["Sensor"].get("Version")
                    if self.resuming:
                        self.resume_update()
                    self.info.emit(message["Sensor"])
                self.ready.emit(ready)
            elif shot := read_shot(message):
                self.shot.emit(shot)

    def send(self, message):
        if self.connected and (self.image is None or self.resuming):  # beim Update wäre es für den Sensor Dateiinhalt
            self.write(message)

    def write(self, message):
        data = json.dumps(message).encode("utf-8")
        self.queue(*(data[start:start + CHUNK] for start in range(0, len(data), CHUNK)))

    def queue(self, *parts):
        """Immer nur ein Stück unterwegs, das nächste nach der Bestätigung: Windows hält sonst die Reihenfolge nicht sicher ein."""
        idle = not self.waiting
        self.waiting.extend(parts)
        if idle:
            self.write_first()

    def write_first(self):
        if self.waiting and self.service:
            self.service.writeCharacteristic(self.service.characteristic(TO_SENSOR), QByteArray(self.waiting[0]))

    def written(self, data):
        if not self.waiting or data != self.waiting[0]:
            return
        self.waiting.popleft()
        if self.waiting:
            self.write_first()
        elif self.image is not None and data == self.block:
            self.block_written(data)

    @Slot(str)
    def command(self, text):
        self.send({"Golf": text})

    @Slot(object)
    def club_selected(self, club_data):
        self.player = club_data
        if club_data:
            player = club_data["Player"]
            self.send({"Code": 201, "Player": {"Handed": player.get("Handed", "RH"), "Club": player["Club"]}})

    # ------------------------------------------------------------------ Rohdaten, Gegenstück zu pflegeRoh in golfsensor.ino

    def raw_message(self, message):
        """Der Sensor kündigt einen Schwung an, danach wird Stück für Stück geholt. Schläge haben so immer Vorrang."""
        swing, data = self.swing, message.get("Data")
        if data is None:
            count, acc, gyro = message.get("Count"), number(message, "Acc"), number(message, "Gyro")
            if message.get("Kind") == "ohne":
                self.missed.emit(str(message.get("Text") or "Grund unbekannt"))
            if type(message.get("Id")) is int and type(count) is int and 0 < count <= MAX_RAW and acc and gyro:
                self.swing = {"id": message["Id"], "count": count, "kind": message.get("Kind"), "acc": acc, "gyro": gyro, "data": b"",
                              "details": raw_details(message, count)}
                self.raw_tries = 0
                self.request_raw()
            return
        if swing is None or message.get("Id") != swing["id"] or message.get("Start") != len(swing["data"]) // SAMPLE:
            return
        try:
            part = base64.b64decode(data, validate=True)
        except (TypeError, ValueError):
            return
        if not part or len(part) % SAMPLE:
            return
        swing["data"] += part
        self.raw_tries = 0
        if len(swing["data"]) < swing["count"] * SAMPLE:
            self.request_raw()
        else:
            self.raw_timer.stop()
            self.swing = None
            self.raw.emit(swing)

    def request_raw(self):
        self.raw_timer.start(RAW_MS)
        self.command(f"roh {self.swing['id']} {len(self.swing['data']) // SAMPLE}")

    def raw_missing(self):
        """Ein Funkpaket ging verloren: Den Rest der halben Nachricht wegwerfen und das Stück noch einmal holen."""
        self.buffer = ""
        self.raw_tries += 1
        if self.swing and self.raw_tries <= RAW_TRIES:
            self.request_raw()
        else:
            self.swing = None

    # ------------------------------------------------------------------ Firmware-Update, Gegenstück zu golfsensor/update.h

    @Slot(object)
    def start_update(self, image):
        if self.image is not None:
            return
        if not self.connected:
            self.update.emit("fehler", "Der Sensor ist nicht verbunden")
            return
        self.image, self.block, self.sent, self.percent = image, None, 0, -1
        self.version, self.before, self.tries, self.resuming = read_firmware(image), self.running, 0, False
        self.request_update()

    def request_update(self):
        self.write({"Golf": f"update {len(self.image)} {zlib.crc32(self.image):08x}"})
        self.update_timer.start(ANSWER_MS)

    def resume_update(self):
        """Wieder verbunden. Vielleicht kam doch alles an und der Sensor läuft schon mit der neuen Firmware."""
        self.resuming = False
        if self.running == self.version != self.before:
            self.end_update("neustart")
        else:
            self.request_update()

    def update_message(self, message):
        if self.image is None:
            return
        state = message.get("State")
        if state == "start":
            text = str(message.get("Text") or "0")
            self.sent = min(int(text), len(self.image)) if text.isdecimal() else 0
            self.update_timer.start(UPLOAD_MS)
            self.next_block()
        elif state == "fertig":
            self.end_update("neustart")
        elif state == "fehler":
            # Neu verbinden: Ein noch unterwegs befindliches Stück der Datei soll nicht als Befehl gelesen werden
            self.end_update("fehler", str(message.get("Text") or "Der Sensor hat abgelehnt"))
            self.lost("Update abgelehnt")

    def next_block(self):
        mtu = self.controller.mtu()
        size = min(mtu, 247) - 3 if mtu > 23 else CHUNK
        self.block = self.image[self.sent:self.sent + size]
        self.queue(self.block)

    def block_written(self, data):
        self.sent, self.block = self.sent + len(data), None
        self.update_timer.start(UPLOAD_MS)
        percent = self.sent * 100 // len(self.image)
        if percent != self.percent:
            self.percent, self.tries = percent, 0
            self.update.emit("läuft", str(percent))
        if self.sent < len(self.image):
            self.next_block()

    def service_failed(self, error):
        logging.debug(f"Golfsensor: Dienst meldet {error}")
        self.lost("Ein Stück kam nicht an")

    def end_update(self, state, text=""):
        self.update_timer.stop()
        self.image, self.block, self.resuming = None, None, False
        self.update.emit(state, text)

    @Slot()
    def close(self):
        self.closed = True
        self.stop_search()
        self.retry_timer.stop()
        self.update_timer.stop()
        self.drop()
        if self.worker_thread:  # erst nach dem Aufräumen, sonst bliebe close() ungelesen liegen
            self.worker_thread.quit()
