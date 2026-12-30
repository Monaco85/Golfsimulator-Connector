"""Seite „Sensor“: Golfsensor verbinden, am Garmin R10 anlernen und danach allein mit ihm spielen."""
import sys
from datetime import datetime
from pathlib import Path
from threading import Thread
from time import monotonic

from PySide6.QtCore import QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from src.ball_data import BallData
from src.clubhouse_style import CREAM, SOFT
from src.golf_sensor import CLUBS, GolfSensor, firmware_time, read_firmware
from src.sensor_model import EARLY_SECONDS, MATCH_SECONDS, MIN_SHOTS, TARGETS, SensorModel
from src.sensor_raw import FOLDER, pack, save_raw
from src.shot_model import number

try:
    import winsound
except ImportError:
    winsound = None

GREEN, YELLOW = "#7FD49B", "#F0C062"
SHOT_VALUES = ("club_speed", "speed", "vla", "hla")
CAMERA_MS = 8000  # so lange wartet ein Schlag auf die Richtung der Kamera
RAW_SECONDS = 60  # so lange nach dem Schlag gehören Rohdaten noch zu ihm


# Mitgelieferte Firmware: im fertigen Programm neben der EXE, sonst im Quellcode-Ordner
FIRMWARE = (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]) / \
    "firmware" / "golfsensor.ino.bin"


def included_firmware():
    """Stand der mitgelieferten Firmware oder None."""
    try:
        return read_firmware(FIRMWARE.read_bytes())
    except (OSError, ValueError):
        return None


def ready_sound():
    if winsound:
        # Beep wartet, bis der Ton zu Ende ist
        Thread(target=winsound.Beep, args=(1050, 180), daemon=True).start()
    else:
        QApplication.beep()


def to_ball_data(values, club):
    data = BallData()
    data.from_gspro({
        "BallData": {"Speed": values["speed"], "SpinAxis": values["spin_axis"], "TotalSpin": values["total_spin"],
                     "HLA": values["hla"], "VLA": values["vla"]},
        "ClubData": {"Speed": values["club_speed"], "Path": values["path"], "FaceToTarget": values["face_to_target"]}})
    data.angle_of_attack, data.speed_at_impact = values["angle_of_attack"], values["club_speed"]
    data.club, data.good_shot = club, True
    return data


class SensorPage(QWidget):
    simulator_shot = Signal(object)
    log = Signal(str)
    # Für die Driving Range
    range_wanted = Signal()
    range_shot = Signal(dict)         # Schlag vom Sensor oder R10
    range_r10 = Signal(str, dict)     # R10-Werte zu einem Schlag, der schon gemeldet ist
    range_raw = Signal(object, dict)  # Kennung des Schlags oder None, Rohdaten
    state_changed = Signal(str, bool)  # Text und ob geschlagen werden kann
    range_club_changed = Signal()

    def __init__(self, settings, path):
        super().__init__()
        self.settings, self.sensor = settings, None
        self.model, self.path = SensorModel(path), Path(path)
        self.club_data, self.connected, self.filling = None, False, False
        self.sensor_ready, self.r10_ready, self.announced = False, False, False
        self.firmware, self.new_firmware, self.update_text = None, None, ""  # Stand im Sensor, Stand der Datei, laufendes Update
        self.restarting, self.included, self.offered = False, included_firmware(), False

        self.range_id, self.range_at = 0, None  # letzter Sensorschlag und wann er kam
        self.single_r10 = None  # R10-Schlag, zu dem der Sensor noch nichts gemeldet hat
        # Nimmt den Schläger, fordert einen Clip an und sagt, ob eine Kamera gleich die Richtung liefert
        self.camera_wanted = lambda club: False
        self.held = None  # Schlag, der noch auf die Kamera wartet
        self.camera_timer = QTimer(self, singleShot=True, interval=CAMERA_MS)
        self.camera_timer.timeout.connect(lambda: self.camera_done(None, "die Kamera war zu langsam"))
        self.table_timer = QTimer(self, singleShot=True, interval=200)
        self.table_timer.timeout.connect(self.refresh)
        self.sensor_club = None, None  # fest eingestellter Schläger und der, mit dem der Sensor rechnet

        self.enabled = QCheckBox("Golfsensor verbinden")
        self.enabled.setChecked(settings.sensor_enabled)
        self.mode = QComboBox()
        self.mode.addItem("Anlernen: R10 spielt, Sensor lernt mit", "lernen")
        self.mode.addItem("Spielen: Sensor spielt", "spielen")
        self.mode.setCurrentIndex(self.mode.findData(settings.sensor_mode))
        self.status = QLabel(wordWrap=True)
        self.sound = QCheckBox("Ton bei „Bereit“")
        self.sound.setChecked(settings.sensor_sound)
        self.camera = QCheckBox("Richtung von der Kamera")
        self.camera.setChecked(settings.sensor_camera)
        self.camera.setToolTip("Wenn der Sensor spielt: Tempo und Spin misst der Sensor, Richtung und Schlagfläche das Handy. "
                               "Der Ball fliegt dadurch einige Sekunden später.\nDafür muss die Kamera Richtung und Schlagfläche "
                               "mit diesem Schläger schon gelernt haben (Seite „Schläge“, Knopf „Neu lernen“).")
        self.ready = QLabel(alignment=Qt.AlignCenter)
        self.last = QLabel(wordWrap=True)
        self.last.setStyleSheet(f"color: {SOFT}")
        row = QHBoxLayout()
        row.addWidget(self.enabled)
        row.addWidget(self.mode)
        row.addWidget(self.sound)
        row.addWidget(self.camera)
        row.addWidget(self.status, 1)
        self.search = QPushButton("Neu suchen")
        self.search.clicked.connect(lambda: self.sensor and self.sensor.search_wanted.emit())
        row.addWidget(self.search)
        driving_range = QPushButton("Driving Range")
        driving_range.setToolTip("Ballflug und Schwung in 3D, auch ohne Simulator.")
        driving_range.clicked.connect(lambda: self.range_wanted.emit())
        row.addWidget(driving_range)
        export = QPushButton("Testdaten sichern")
        export.setToolTip("Schläge, Rohdaten der letzten Schwünge und das Protokoll des Sensors als ZIP auf den Desktop legen.")
        export.clicked.connect(self.export)
        row.addWidget(export)
        restart = QPushButton("Neu anlernen")
        restart.setToolTip("Nach einem Umbau des Sensors: alle bisherigen Schläge abwählen. Gelöscht wird nichts.")
        restart.clicked.connect(self.restart)
        row.addWidget(restart)

        # Einstellungen liegen im Sensor. Was er meldet, wird angezeigt, Änderungen gehen als Befehl zu ihm
        self.setup = QWidget()
        setup = QHBoxLayout(self.setup)
        setup.setContentsMargins(0, 0, 0, 0)
        for text, tip, command in (
                ("Kalibrieren 1: hängen", "Schläger am Griffende locker halten, der Kopf hängt frei nach unten.", "haltung1"),
                ("Kalibrieren 2: aufstellen", "Wie beim Ansprechen: Sohle flach, Schlagfläche gerade zum Ziel.", "haltung2")):
            button = QPushButton(text)
            button.setToolTip(tip + " Nach dem Drücken bleiben 5 Sekunden.")
            button.clicked.connect(lambda _=False, command=command: self.command(command))
            setup.addWidget(button)
        self.mounted = QComboBox()
        self.mounted.addItem("Schläger wie im Simulator", "")
        for club in CLUBS:
            self.mounted.addItem(f"Sensor sitzt am {club}", club)
        self.mounted.activated.connect(lambda _: self.command(f"fest {self.mounted.currentData()}".strip()))
        self.left_handed = QCheckBox("Linkshänder")
        self.left_handed.clicked.connect(lambda on: self.command("links" if on else "rechts"))
        self.dry = QCheckBox("Schwünge ohne Ball zählen")
        self.dry.clicked.connect(lambda on: self.command("trocken" if on else "ball"))
        self.dry.setToolTip("Zum Ausprobieren: Jeder Schwung zählt, auch ein Probeschwung.")
        self.air = QCheckBox("Mit Luftbällen spielen")
        self.air.clicked.connect(lambda on: self.command("luft" if on else "ball"))
        self.firmware_button = QPushButton("Firmware aktualisieren …")
        self.firmware_button.clicked.connect(self.choose_firmware)
        self.info = QLabel(wordWrap=True)
        for widget in (self.mounted, self.left_handed, self.air, self.dry, self.firmware_button):
            setup.addWidget(widget)
        setup.addWidget(self.info, 1)

        left = QGroupBox("Wie weit liegt der Sensor neben dem R10?")
        left_layout = QVBoxLayout(left)
        self.goals = self.table(["Wert", "Schläge", "Sensor roh", "Angelernt", "Stand"])
        self.goals.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        left_layout.addWidget(self.goals, 1)
        text = QLabel(
            "Mittlere Abweichung. „Angelernt“ wird an Schlägen geprüft, die beim Lernen nicht dabei waren, und gilt nur, "
            f"wenn es besser ist als der rohe Sensor.<br><br>Ab {MIN_SHOTS} Schlägen wird korrigiert, belastbar wird es ab "
            "etwa 30. Dabei bewusst mischen: langsam und voll, links und rechts. Nach einem Umbau des Sensors neu "
            "kalibrieren und „Neu anlernen“ drücken.", wordWrap=True)
        text.setStyleSheet(f"color: {SOFT}")
        left_layout.addWidget(text)

        right = QGroupBox("Gemeinsame Schläge: Sensor roh → angelernt | R10")
        right_layout = QVBoxLayout(right)
        self.shots = self.table(["Lernen", "Zeit", "Schläger", *(TARGETS[k][0] for k in SHOT_VALUES), "R10 nach", "Hinweis"])
        self.shots.horizontalHeader().setStretchLastSection(True)
        self.shots.itemChanged.connect(self.training_changed)
        right_layout.addWidget(self.shots)
        body = QHBoxLayout()
        body.addWidget(left, 2)
        body.addWidget(right, 3)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.setup)
        layout.addWidget(self.ready)
        layout.addWidget(self.last)
        layout.addLayout(body, 1)

        self.enabled.toggled.connect(self.settings_changed)
        self.sound.toggled.connect(self.settings_changed)
        self.camera.toggled.connect(self.settings_changed)
        self.mode.currentIndexChanged.connect(self.settings_changed)
        self.refresh()
        self.start()

    @staticmethod
    def table(heads):
        table = QTableWidget(0, len(heads))
        table.setHorizontalHeaderLabels(heads)
        table.verticalHeader().hide()
        table.setShowGrid(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        return table

    # ------------------------------------------------------------------ Verbindung

    def settings_changed(self, *_):
        self.settings.sensor_enabled = self.enabled.isChecked()
        self.settings.sensor_mode = self.mode.currentData()
        self.settings.sensor_sound = self.sound.isChecked()
        self.settings.sensor_camera = self.camera.isChecked()
        self.settings.save()
        self.start()

    def start(self):
        if not self.settings.sensor_enabled:
            self.close_sensor()
            self.show_status("Aus")
        elif self.sensor is None:
            sensor = self.sensor = GolfSensor()
            sensor.shot.connect(self.sensor_shot)
            sensor.ready.connect(self.ready_changed)
            sensor.info.connect(self.show_info)
            sensor.state.connect(self.connection_changed)
            sensor.update.connect(self.update_changed)
            sensor.missed.connect(self.swing_missed)
            sensor.raw.connect(self.save_swing)
            sensor.club_selected(self.club_data)
            sensor.start_thread()
            sensor.search_wanted.emit()
        else:
            self.show_ready()

    def close_sensor(self):
        if self.sensor:
            self.sensor.shutdown()
            self.sensor = None
        self.connected = self.sensor_ready = False
        self.new_firmware, self.update_text, self.restarting = None, "", False

    def connection_changed(self, connected, text):
        if self.sensor is None:
            return
        if connected != self.connected:
            self.log.emit("Verbunden" if connected else "Verbindung getrennt")
        self.connected, self.sensor_ready = connected, False
        self.show_status("Sensor verbunden" if connected else text)

    def show_status(self, text):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {GREEN if self.connected else YELLOW if self.sensor else SOFT}")
        self.search.setVisible(self.sensor is not None and not self.connected)
        self.setup.setVisible(self.connected)
        self.setup.setEnabled(not self.update_text)
        self.show_ready()

    def command(self, text):
        if self.sensor:
            self.sensor.command_wanted.emit(text)

    def show_info(self, info):
        if self.sensor is None:  # kam noch aus dem Bluetooth-Thread nach
            return
        self.info.setText(" · ".join(str(info[key]) for key in ("State", "Text") if info.get(key)))
        self.mounted.setCurrentIndex(max(0, self.mounted.findData(info.get("Mounted"))))
        self.left_handed.setChecked(info.get("Left") is True)
        self.dry.setChecked(info.get("DrySwings") is True)
        self.air.setChecked(info.get("AirBalls") is True)
        self.air.setEnabled("AirBalls" in info)
        self.air.setToolTip("Zählt auch ohne spürbaren Treffer. Erst 1,5 Sekunden ruhig ansprechen, bis „Bereit“ kommt. "
                            "Probeschwünge ohne diese Pause zählen nicht." if "AirBalls" in info else
                            "Dafür braucht der Sensor die neue Firmware.")
        self.show_ready()
        if self.sensor_club != (info.get("Mounted"), info.get("Club")):
            self.sensor_club = info.get("Mounted"), info.get("Club")
            self.range_club_changed.emit()
        self.firmware = info.get("Version") or None
        self.firmware_button.setEnabled(self.firmware is not None)
        self.firmware_button.setText("Neue Firmware aufspielen …" if self.newer() else "Firmware aktualisieren …")
        self.firmware_button.setStyleSheet(f"color: {YELLOW}" if self.newer() else "")
        self.firmware_button.setToolTip(f"Im Sensor: Stand {self.firmware}" if self.firmware else
                                        "Diese Firmware kann noch kein Funk-Update. Einmal die neue per USB aufspielen.")
        if self.restarting and self.firmware:  # erste Meldung nach dem Neustart
            worked = self.firmware == self.new_firmware
            self.end_update(f"Neue Firmware läuft, Stand {self.firmware}" if worked else
                            f"Die neue Firmware startete nicht richtig. Der Sensor ist zurück auf Stand {self.firmware}")
        elif self.newer() and not self.offered and not self.update_text:  # einmal je Programmstart ins Protokoll
            self.offered = True
            self.report("Für den Golfsensor liegt eine neue Firmware bei: Knopf „Neue Firmware aufspielen …“")

    # ------------------------------------------------------------------ Firmware-Update

    def newer(self):
        """Ist die mitgelieferte Firmware neuer als die im Sensor?"""
        included, running = firmware_time(self.included), firmware_time(self.firmware)
        return bool(included and running and included > running)

    def choose_firmware(self):
        if self.included:
            box = QMessageBox(self)
            box.setWindowTitle("Golfsensor")
            when = firmware_time(self.included)
            box.setText("Eine neue Firmware für den Golfsensor liegt bei." if self.newer() else
                        "Der Sensor hat schon die mitgelieferte Firmware oder eine neuere.")
            running = firmware_time(self.firmware)
            box.setInformativeText(f"Im Sensor: {running:%d.%m.%Y %H:%M}\nMitgeliefert: {when:%d.%m.%Y %H:%M}\n\n"
                                   "Das Aufspielen dauert 2 bis 4 Minuten. Der Sensor bleibt dabei eingeschaltet und in der Nähe. "
                                   "Kalibrierung und Einstellungen bleiben." if running and when else "")
            install = box.addButton("Aufspielen" if self.newer() else "Trotzdem aufspielen", QMessageBox.ButtonRole.AcceptRole)
            other = box.addButton("Andere Datei …", QMessageBox.ButtonRole.ActionRole)
            cancel = box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(install if self.newer() else cancel)
            box.exec()
            if box.clickedButton() is install:
                self.update_firmware(FIRMWARE)
            if box.clickedButton() is not other:
                return
        path, _ = QFileDialog.getOpenFileName(self, "Firmware für den Golfsensor", "", "Golfsensor-Firmware (*.ino.bin)")
        if path:
            self.update_firmware(path)

    def update_firmware(self, path):
        if self.sensor is None or not self.firmware or self.update_text:
            return
        try:
            image = Path(path).read_bytes()
            self.new_firmware = read_firmware(image)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Golfsensor", str(error))
            return
        self.show_update("Update beginnt")
        self.sensor.update_wanted.emit(image)

    def update_changed(self, state, text):
        if self.sensor is None:
            return
        if state == "läuft":
            self.show_update(f"Update {text} % – Sensor in der Nähe und eingeschaltet lassen")
        elif state == "wartet":
            self.show_update(f"Funk bei {text} % unterbrochen – geht gleich weiter, Schläger näher an den PC")
        elif state == "neustart":
            self.restarting = True
            self.show_update("Sensor startet neu – Connector bis zu 5 Minuten offen lassen")
        else:
            self.end_update(f"Update abgebrochen: {text}. Die bisherige Firmware bleibt im Sensor")

    def show_update(self, text):
        self.update_text = text
        self.setup.setEnabled(not text)
        self.show_ready()

    def end_update(self, text):
        self.new_firmware, self.restarting = None, False
        self.show_update("")
        self.report(text)

    def ready_changed(self, ready):
        self.sensor_ready = ready and self.sensor is not None
        self.show_ready()

    def r10_state(self, state):
        self.r10_ready = state == "WAITING"
        self.show_ready()

    def show_ready(self):
        """Zeigt groß an, ob geschlagen werden kann. Der Ton kommt einmal je Ansprechen."""
        self.ready.setVisible(self.connected or bool(self.update_text))
        ready = False
        if self.update_text:
            text, self.announced = self.update_text, False
        elif self.club == "PT":
            text = "Putter: Die Kamera zählt"
        elif not self.sensor_ready:
            text, self.announced = "Ball ansprechen und ruhig halten", False
            if self.air.isChecked():
                text = "Luftball ansprechen und 1,5 Sekunden ruhig halten"
        elif not self.plays() and not self.r10_ready:
            text = "Kurz warten: Der R10 ist noch nicht messbereit"
        else:
            text, ready = "Bereit – schlagen", True
        self.ready.setText(text)
        self.ready.setStyleSheet(f"font-size: 30px; font-weight: 600; padding: 10px; color: {GREEN if ready else YELLOW}")
        self.state_changed.emit(*self.state(text, ready))
        if ready and not self.announced:
            self.announced = True
            if self.settings.sensor_sound:
                ready_sound()

    def state(self, text=None, ready=None):
        """Text für die Driving Range, leer ohne Sensor."""
        shown = self.connected or bool(self.update_text)
        return (self.ready.text() if text is None else text) if shown else "", bool(shown and (self.announced if ready is None else ready))

    def club_selected(self, club_data):
        self.club_data = club_data
        if self.sensor:
            self.sensor.club_wanted.emit(club_data)
        self.show_ready()

    @property
    def club(self):
        return self.club_data["Player"]["Club"] if self.club_data else None

    def plays(self):
        """Der Sensor liefert die Schläge für den Simulator, der R10 dient nur noch als Vergleich.

        Ist er nicht verbunden, spielt der R10. Reißt der Funk gleich nach einem Schlag ab, zählt der nicht noch einmal.
        """
        if self.sensor is None or self.settings.sensor_mode != "spielen":
            return False
        just_played = self.range_at is not None and monotonic() - self.range_at < MATCH_SECONDS
        return self.connected or self.held is not None or just_played

    # ------------------------------------------------------------------ Schläge

    def sensor_shot(self, sensor):
        if self.sensor is None or self.club == "PT":
            return
        club = sensor.get("club") or self.club
        if self.held:
            self.camera_done(None, "der nächste Schlag ist schon da")
        early = self.model.sensor_shot(sensor, club)
        values = self.model.correct(sensor, club)
        self.range_id, self.range_at, self.single_r10 = self.range_id + 1, monotonic(), None
        held = {"sensor": sensor, "club": club, "values": values, "id": str(self.range_id),
                "r10": early[0]["r10"] if early and early[0] else None}
        text = (f"Schläger {values['club_speed']:.0f} mph, Ball {values['speed']:.0f} mph, "
                f"Abflug {values['vla']:.1f}°, Richtung {values['hla']:.1f}°")
        if sensor["saturated"]:
            text += " · Gyro am Anschlag, Werte unsicher"
            if sensor.get("saturated_ms"):
                text += f" ({sensor['saturated_ms']:.0f} ms)"
        if sensor["no_ball"]:
            text += " · ohne Stoß erkannt"
        if self.camera_wanted(club):
            self.held = held
            self.camera_timer.start()
            text += " · wartet auf die Richtung der Kamera"
        else:
            self.play(held)
        if not self.plays() and not early:
            text += " · wartet auf den R10"
        self.report(text)
        if early:
            self.paired(*early)

    def play(self, shot):
        self.range_shot.emit({"id": shot["id"], "club": shot["club"], "links": self.left(), "quelle": "sensor", "flug": shot["values"],
                              "werte": shot["sensor"], "r10": shot["r10"]})
        if self.plays():
            self.simulator_shot.emit(to_ball_data(shot["values"], self.club))
        if shot.get("raw"):
            self.range_raw.emit(shot["id"], shot["raw"])

    def camera_done(self, values, reason=""):
        """Die Kamera hat gemessen (values: alle Werte mit ihrer Richtung) oder kann es nicht: Jetzt fliegt der Ball."""
        shot, self.held = self.held, None
        self.camera_timer.stop()
        if shot is None:
            return
        if values:
            shot["values"] = values
        self.report(f"Richtung {values['hla']:.1f}°, Schlagfläche {values['face_to_target']:.1f}° von der Kamera" if values else
                    f"Richtung vom Sensor, {reason}")
        self.play(shot)

    def show_single_r10(self, shot):
        """Der Sensor hat zu diesem R10-Schlag nichts gemeldet: Dann zeigt die Range ihn allein."""
        if shot is self.single_r10:
            self.single_r10 = None
            self.range_shot.emit(shot)

    def range_club(self):
        """Schläger für die Driving Range und ob er fest am Sensor eingestellt ist."""
        mounted, used = self.sensor_club if self.connected else (None, None)
        return mounted or self.club or used, bool(mounted)

    def left(self):
        """Linkshänder? None, solange es niemand gesagt hat."""
        if self.connected and self.left_handed.isChecked():
            return True
        handed = ((self.club_data or {}).get("Player") or {}).get("Handed")
        return handed == "LH" if handed else False if self.connected else None

    def r10_shot(self, ball_data):
        if self.club == "PT":
            return
        club = ball_data.club or self.club
        shot = None
        if self.sensor is not None:
            shot, message = self.model.r10_shot(vars(ball_data), club)
            self.paired(shot, message)
        if shot:
            if self.held:
                self.held["r10"] = shot["r10"]
            else:
                self.range_r10.emit(str(self.range_id), shot["r10"])
            return
        values = {key: number(getattr(ball_data, key, None)) for key in TARGETS}
        self.single_r10 = single = {"id": None, "club": club, "links": self.left(), "quelle": "r10", "flug": values}
        # Der Sensor darf sich kurz danach noch melden, dann gehören beide zusammen
        if self.connected:
            QTimer.singleShot(EARLY_SECONDS * 1000 + 200, self, lambda: self.show_single_r10(single))
        else:
            self.show_single_r10(single)

    def paired(self, shot, message):
        self.report(message if shot is None or shot["hinweis"] else
                    f"R10-Werte zugeordnet, {sum(s['lernen'] for s in self.model.shots)} Schläge zum Lernen")
        self.table_timer.start()

    def swing_missed(self, reason):
        if self.sensor is not None and not self.update_text:
            if "unmöglich" in reason:
                reason += ". Sitzt der Sensor fest? Dann neu kalibrieren."
            self.report(f"Schwung nicht gezählt: {reason}")

    def save_swing(self, raw):
        # Rohdaten kommen einige Sekunden nach dem Schlag und nur zum letzten Schwung
        own = raw["kind"] == "schlag" and self.range_at is not None and monotonic() - self.range_at < RAW_SECONDS
        if own and self.held:
            self.held["raw"] = raw  # die Range kennt den Schlag erst, wenn die Kamera fertig ist
        else:
            self.range_raw.emit(str(self.range_id) if own else None, raw)
        if own:
            self.range_at = None
        try:
            save_raw(self.path.parent / FOLDER, raw)
        except OSError as error:
            self.log.emit(f"Rohdaten nicht gespeichert: {error}")

    def export(self):
        desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        target = Path(desktop) / f"Golfsensor-Testdaten-{datetime.now():%Y-%m-%d_%H-%M-%S}.zip"
        try:
            count = pack(self.path, target)
        except OSError as error:
            QMessageBox.warning(self, "Golfsensor", f"Die Testdaten ließen sich nicht sichern: {error}")
            return
        self.report(f"Testdaten liegen auf dem Desktop: {target.name} ({len(self.model.shots)} Schläge, {count} Rohdaten)")

    def report(self, text):
        self.last.setText(f"{datetime.now():%H:%M:%S}  {text}")
        self.log.emit(text)

    def training_changed(self, item):
        if not self.filling and item.column() == 0:
            self.model.set_training(item.data(Qt.UserRole), item.checkState() == Qt.Checked)
            self.refresh()

    def restart(self):
        self.model.set_training(None, False)
        self.refresh()

    def refresh(self):
        self.filling = True
        for table in (self.goals, self.shots):
            table.setUpdatesEnabled(False)
        self.goals.setRowCount(len(TARGETS))
        for row, (key, (name, unit, _)) in enumerate(TARGETS.items()):
            goal, digits = self.model.targets[key], 0 if unit == "rpm" else 1
            known = "roh" in goal
            state = "korrigiert" if goal["gilt"] else "roh ist besser" if known else f"noch {MIN_SHOTS - goal['anzahl']} Schläge"
            cells = (name, str(goal["anzahl"]), f"± {goal['roh']:.{digits}f} {unit}" if known else "–",
                     f"± {goal['angelernt']:.{digits}f} {unit}" if known else "–", state)
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                item.setForeground(QColor((GREEN if goal["gilt"] else SOFT) if column == 4 else CREAM))
                self.goals.setItem(row, column, item)
        shots = self.model.shots[-200:][::-1]
        self.shots.setRowCount(len(shots))
        for row, shot in enumerate(shots):
            learned = self.model.correct(shot["sensor"], shot["schlaeger"], shot["id"])
            use = QTableWidgetItem()
            use.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            use.setCheckState(Qt.Checked if shot["lernen"] else Qt.Unchecked)
            use.setData(Qt.UserRole, shot["id"])
            self.shots.setItem(row, 0, use)
            cells = [datetime.fromisoformat(shot["zeit"]).strftime("%d.%m. %H:%M"), shot["schlaeger"] or "?"]
            for key in SHOT_VALUES:
                truth = shot["r10"].get(key)
                cells.append(f"{shot['sensor'][key]:.1f} → {learned[key]:.1f} | " + ("–" if truth is None else f"{truth:.1f}"))
            for column, value in enumerate((*cells, f"{shot['verzug']:.1f} s", shot["hinweis"]), 1):
                self.shots.setItem(row, column, QTableWidgetItem(value))
        # Einmal am Ende: Passt Qt die Breiten bei jeder Zelle an, steht das ganze Programm fast eine Sekunde
        for table in (self.goals, self.shots):
            table.resizeColumnsToContents()
            table.setUpdatesEnabled(True)
        self.filling = False
