"""Seite „Sensor“: Golfsensor verbinden, am Garmin R10 anlernen und danach allein mit ihm spielen."""
from datetime import datetime
from threading import Thread

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from src.ball_data import BallData
from src.clubhouse_style import CREAM, SOFT
from src.golf_sensor import PORT, GolfSensorServer
from src.sensor_model import MIN_SHOTS, TARGETS, SensorModel

try:
    import winsound
except ImportError:
    winsound = None

GREEN, YELLOW = "#7FD49B", "#F0C062"
SHOT_VALUES = ("club_speed", "speed", "vla", "hla")


def ready_sound():
    if winsound:
        # Beep wartet, bis der Ton zu Ende ist
        Thread(target=winsound.Beep, args=(1050, 180), daemon=True).start()
    else:
        QApplication.beep()


def pc_addresses():
    up, loop = QNetworkInterface.InterfaceFlag.IsUp, QNetworkInterface.InterfaceFlag.IsLoopBack
    return [entry.ip().toString() for card in QNetworkInterface.allInterfaces()
            if card.flags() & up and not card.flags() & loop for entry in card.addressEntries()
            if entry.ip().protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not entry.ip().isLinkLocal()]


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

    def __init__(self, settings, path, port=PORT):
        super().__init__()
        self.settings, self.port, self.server = settings, port, None
        self.model = SensorModel(path)
        self.club_data, self.address, self.filling = None, "", False
        self.sensor_ready, self.r10_ready, self.announced = False, False, False

        self.enabled = QCheckBox("Golfsensor verbinden")
        self.enabled.setChecked(settings.sensor_enabled)
        self.mode = QComboBox()
        self.mode.addItem("Anlernen: R10 spielt, Sensor lernt mit", "lernen")
        self.mode.addItem("Spielen: Sensor spielt", "spielen")
        self.mode.setCurrentIndex(self.mode.findData(settings.sensor_mode))
        self.status = QLabel(wordWrap=True)
        self.sound = QCheckBox("Ton bei „Bereit“")
        self.sound.setChecked(settings.sensor_sound)
        self.ready = QLabel(alignment=Qt.AlignCenter)
        self.last = QLabel(wordWrap=True)
        self.last.setStyleSheet(f"color: {SOFT}")
        row = QHBoxLayout()
        row.addWidget(self.enabled)
        row.addWidget(self.mode)
        row.addWidget(self.sound)
        row.addWidget(self.status, 1)
        restart = QPushButton("Neu anlernen")
        restart.setToolTip("Nach einem Umbau des Sensors: alle bisherigen Schläge abwählen. Gelöscht wird nichts.")
        restart.clicked.connect(self.restart)
        row.addWidget(restart)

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
        layout.addWidget(self.ready)
        layout.addWidget(self.last)
        layout.addLayout(body, 1)

        self.enabled.toggled.connect(self.settings_changed)
        self.sound.toggled.connect(self.settings_changed)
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
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        return table

    # ------------------------------------------------------------------ Verbindung

    def settings_changed(self, *_):
        self.settings.sensor_enabled = self.enabled.isChecked()
        self.settings.sensor_mode = self.mode.currentData()
        self.settings.sensor_sound = self.sound.isChecked()
        self.settings.save()
        self.start()

    def start(self):
        error = ""
        if not self.settings.sensor_enabled:
            self.close_server()
        elif self.server is None:
            try:
                self.server = GolfSensorServer(self.port)
            except OSError as problem:
                error = f"Port {self.port} ist belegt oder gesperrt ({problem})"
            else:
                self.server.shot.connect(self.sensor_shot)
                self.server.ready.connect(self.ready_changed)
                self.server.state.connect(self.connection_changed)
                self.server.club_selected(self.club_data)
        self.show_status(error)

    def close_server(self):
        if self.server:
            self.server.close()
            self.server = None
        self.address, self.sensor_ready = "", False

    def connection_changed(self, connected, address):
        if self.server is None:
            return
        self.address, self.sensor_ready = address if connected else "", False
        self.log.emit(f"Verbunden mit {address}" if connected else "Verbindung getrennt")
        self.show_status()

    def show_status(self, error=""):
        if error or self.server is None:
            text, color = error or "Aus", YELLOW if error else SOFT
        elif self.address:
            text, color = f"Sensor verbunden ({self.address})", GREEN
        else:
            text = f"Wartet auf den Sensor. Dort eintragen: PC {' oder '.join(pc_addresses()) or '?'}, Port {self.server.port}"
            color = YELLOW
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {color}")
        self.show_ready()

    def ready_changed(self, ready):
        self.sensor_ready = ready and self.server is not None
        self.show_ready()

    def r10_state(self, state):
        self.r10_ready = state == "WAITING"
        self.show_ready()

    def show_ready(self):
        """Zeigt groß an, ob geschlagen werden kann. Der Ton kommt einmal je Ansprechen."""
        self.ready.setVisible(bool(self.address))
        ready = False
        if self.club == "PT":
            text = "Putter: Die Kamera zählt"
        elif not self.sensor_ready:
            text, self.announced = "Ball ansprechen und ruhig halten", False
        elif not self.plays() and not self.r10_ready:
            text = "Kurz warten: Der R10 ist noch nicht messbereit"
        else:
            text, ready = "Bereit – schlagen", True
        self.ready.setText(text)
        self.ready.setStyleSheet(f"font-size: 30px; font-weight: 600; padding: 10px; color: {GREEN if ready else YELLOW}")
        if ready and not self.announced:
            self.announced = True
            if self.settings.sensor_sound:
                ready_sound()

    def club_selected(self, club_data):
        self.club_data = club_data
        if self.server:
            self.server.club_selected(club_data)
        self.show_ready()

    @property
    def club(self):
        return self.club_data["Player"]["Club"] if self.club_data else None

    def plays(self):
        """Der Sensor liefert die Schläge für den Simulator, der R10 dient nur noch als Vergleich."""
        return self.server is not None and self.settings.sensor_mode == "spielen"

    # ------------------------------------------------------------------ Schläge

    def sensor_shot(self, sensor):
        if self.club == "PT":
            return
        club = sensor.get("club") or self.club
        self.model.sensor_shot(sensor, club)
        values = self.model.correct(sensor, club)
        text = (f"Schläger {values['club_speed']:.0f} mph, Ball {values['speed']:.0f} mph, "
                f"Abflug {values['vla']:.1f}°, Richtung {values['hla']:.1f}°")
        if sensor["saturated"]:
            text += " · Gyro am Anschlag, Werte unsicher"
        if self.plays():
            self.simulator_shot.emit(to_ball_data(values, self.club))
        else:
            text += " · wartet auf den R10"
        self.report(text)

    def r10_shot(self, ball_data):
        if self.server is None or self.club == "PT":
            return
        shot, message = self.model.r10_shot(vars(ball_data), ball_data.club or self.club)
        self.report(message if shot is None or shot["hinweis"] else
                    f"R10-Werte zugeordnet, {sum(s['lernen'] for s in self.model.shots)} Schläge zum Lernen")
        self.refresh()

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
        self.filling = False
