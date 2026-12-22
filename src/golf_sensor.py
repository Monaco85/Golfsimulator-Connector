"""Empfang des Golfsensors (ESP32 am Schläger), unabhängig vom gewählten Launch Monitor.

Der Sensor verbindet sich per TCP und schickt Schläge als Open-Connect-JSON. Er bekommt dafür die
Schlägerwahl des Simulators. Der R10 läuft gleichzeitig weiter.
"""
import json
import logging
import math
import select
import socket
from threading import Event, Lock, Thread

from PySide6.QtCore import QObject, Signal

from src.phone_capture import club_code

PORT = 9234
MAX_BUFFER = 16384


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


class GolfSensorServer(QObject):
    shot = Signal(dict)
    state = Signal(bool, str)
    ready = Signal(bool)  # Schläger steht ruhig in der Ansprechposition

    def __init__(self, port=PORT, address="0.0.0.0"):
        super().__init__()
        self.stop_event, self.lock, self.client, self.player = Event(), Lock(), None, None
        # Unter Windows darf kein zweites Programm denselben Port mitbenutzen
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind((address, port))
            self.listener.listen()
        except OSError:
            self.listener.close()
            raise
        self.port = self.listener.getsockname()[1]
        self.thread = Thread(target=self.run, name="golfsensor", daemon=True)
        self.thread.start()

    def run(self):
        buffer = ""
        while not self.stop_event.is_set():
            try:
                readable, _, _ = select.select([self.listener, *([self.client] if self.client else [])], [], [], 0.25)
                if self.listener in readable:
                    # Neue Verbindung löst die alte ab: Nach Reset oder leerem Akku meldet sich der Sensor nie ab
                    client, address = self.listener.accept()
                    client.settimeout(1)
                    self.drop()
                    self.client, buffer = client, ""
                    self.state.emit(True, address[0])
                    self.send(self.player)
                elif self.client and self.client in readable:
                    try:
                        data = self.client.recv(4096)
                    except OSError:
                        data = b""
                    if not data:
                        self.drop()
                        self.state.emit(False, "")
                        continue
                    messages, buffer = split_messages(buffer + data.decode("utf-8", "replace"))
                    if len(buffer) > MAX_BUFFER:
                        buffer = ""
                    for message in messages:
                        self.send({"Code": 200, "Message": "Shot received successfully"})
                        if (ready := read_ready(message)) is not None:
                            self.ready.emit(ready)
                        elif shot := read_shot(message):
                            self.shot.emit(shot)
            except (OSError, ValueError):
                if not self.stop_event.is_set():
                    logging.exception("Golfsensor: Verbindung gestört")
                    self.drop()
                    self.state.emit(False, "")
                    self.stop_event.wait(0.5)

    def send(self, message):
        with self.lock:
            if not message or not self.client:
                return
            try:
                self.client.sendall(json.dumps(message).encode("utf-8"))
            except OSError:
                logging.debug("Golfsensor: Senden fehlgeschlagen")

    def drop(self):
        with self.lock:
            if self.client:
                self.client.close()
            self.client = None

    def club_selected(self, club_data):
        self.player = club_data
        self.send(club_data)

    def close(self):
        self.stop_event.set()
        self.thread.join(3)
        self.drop()
        self.listener.close()
