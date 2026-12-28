"""Hauptseite des Connectors: Handyschlaege ansehen, mit dem R10 vergleichen, korrigieren und nachlernen."""
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from src.clubhouse_style import CREAM, GOLD, SOFT
from src.phone_capture import BALL_TYPES, CAMERAS, club_code
from src.shot_analysis import (current_measurement, find_ball, frames, is_colored, live_check, measure, read_json,
                               recorded_fps, remeasure, search_window, to_gray, write_json)
from src.shot_model import LOFTS, TARGETS, ShotModel, effective_shot, shot_folders, update_annotation
from src.VideoView import VideoView

TRIGGERS = {"garmin_r10": "R10", "golf_sensor": "Sensor", "camera_takeaway": "Kamera", "camera": "Kamera", "test": "Test"}
TABLE_TARGETS = {"club_speed": "Schläger mph", "speed": "Ball mph", "vla": "Abflug °", "hla": "Richtung °"}
GREEN, YELLOW, RED = "#7FD49B", "#F0C062", "#FF8F7E"


def show_value(value, unit=""):
    if not isinstance(value, (int, float)):
        return "–"
    return f"{value:.0f}" if unit == "rpm" else f"{value:.1f}"


def camera_status(status, live, live_at):
    """Statuszeilen und Warnungen eines verbundenen Handys als Rich Text."""
    fps, warn = status.get("fps") or 0, []
    lines = [f"{status.get('device', '')} · Schläger {status.get('club') or 'wie PC'}",
             f"{fps} fps (gemessen {float(status.get('measured_fps') or 0):.0f}) · "
             f"{status.get('width', 0)}×{status.get('height', 0)}"]
    if fps < 200:
        warn.append("keine 240 fps")
    exposure = float(status.get("exposure_us") or 0)
    if exposure > 0:
        lines.append(f"Verschluss 1/{1e6 / exposure:.0f} s · ISO {status.get('iso', '?')} · EV {status.get('exposure_ev', 0)}")
        if exposure > 1000:
            warn.append("mehr Licht, Ziel ist 1/1000 s")
    lines.append(f"Fokus {status.get('focus', '?')} · Puffer {float(status.get('buffer_s') or 0):.1f} s · "
                 f"{float(status.get('temp') or 0):.0f} °C · offene Uploads {status.get('pending', 0)}")
    if live:
        balls = [f"{count} {name}" for count, name in zip(live[1], ("weiß", "rot/orange")) if count]
        lines.append(f"Helligkeit {live[0]:.0f}/255 · " + (f"Ball erkannt: {', '.join(balls)}" if balls else "Ball nicht erkannt"))
    if live_at and time.time() - live_at > 5:
        lines.append(f"Live-Bild {time.time() - live_at:.0f} s alt")
    if warn:
        lines.append(f"<b style='color:{YELLOW}'>{' · '.join(warn)}</b>")
    return "<br>".join(lines)


class LiveCamera(QWidget):
    """Live-Bild und Status eines Handys. Klick ins Bild stellt dort scharf."""

    def __init__(self, role, page):
        super().__init__()
        self.role, self.page, self.shown_at, self.live = role, page, 0.0, None
        self.picture = QLabel(alignment=Qt.AlignCenter)
        self.picture.setToolTip("Klick stellt die Kamera auf diese Stelle scharf")
        self.picture.installEventFilter(self)
        self.info = QLabel(wordWrap=True, textFormat=Qt.RichText)
        auto = QPushButton("Autofokus")
        auto.clicked.connect(lambda: page.send_focus(role, auto=True))
        title = QLabel(f"<b style='color:{GOLD}'>Kamera {role}</b>")
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(title, 0, 0)
        layout.addWidget(auto, 0, 1, Qt.AlignRight)
        layout.addWidget(self.picture, 1, 0, 1, 2)
        layout.addWidget(self.info, 2, 0, 1, 2)
        self.hide()

    def eventFilter(self, _, event):
        if event.type() == QEvent.MouseButtonPress and not self.picture.pixmap().isNull():
            size = self.picture.pixmap().deviceIndependentSize()
            x = (event.position().x() - (self.picture.width() - size.width()) / 2) / size.width()
            y = (event.position().y() - (self.picture.height() - size.height()) / 2) / size.height()
            if 0 <= x < 1 and 0 <= y < 1:
                self.page.send_focus(self.role, x, y)
        return False

    def refresh(self, status, preview, live_on):
        self.setVisible(status is not None)
        if status is None:
            self.live = None
            return
        self.picture.setVisible(live_on)
        if live_on and preview and preview[1] > self.shown_at:
            self.shown_at = preview[1]
            image, brightness, balls = live_check(preview[0])
            if image is not None:
                self.live = (brightness, balls)
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                pixmap = QPixmap.fromImage(QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3,
                                                  QImage.Format_RGB888))
                self.picture.setPixmap(pixmap.scaled(256, 260, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.info.setText(camera_status(status, self.live, preview[1] if preview and live_on else None))


class ShotsPage(QWidget):
    clip_arrived = Signal(str, str)
    measured = Signal(str, str, object)
    clip_measured = Signal(str, str, object)  # nur neu angekommene Clips, einmal je Clip
    clip_loaded = Signal(int, object, int)
    training_text = Signal(str)
    training_done = Signal(object, object)
    model_changed = Signal()
    log = Signal(str)

    def __init__(self, capture_getter, shots_root, settings, sidebar=()):
        super().__init__()
        self.capture_getter, self.root, self.settings = capture_getter, Path(shots_root), settings
        self.root.mkdir(parents=True, exist_ok=True)
        self.model = ShotModel(self.root)
        # Eine Warteschlange fuer alles, was Messdateien schreibt; das Videoladen laeuft daneben
        self.worker = ThreadPoolExecutor(1, "auswertung")
        self.loader = ThreadPoolExecutor(1, "video")
        self.waiting, self.shots, self.signature = set(), {}, None
        self.arrived = set()
        self.folder, self.cam, self.result, self.load_id = None, None, None, 0
        self.loaded_range, self.filling = None, False
        self.training, self.closing, self.last_preview = False, False, 0.0

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 6, 0, 0)
        outer.addWidget(self.build_sidebar(sidebar))
        upper = QSplitter(Qt.Horizontal)
        upper.addWidget(self.build_player())
        upper.addWidget(self.build_comparison())
        upper.setSizes([760, 400])
        upper.setStretchFactor(0, 1)
        split = QSplitter(Qt.Vertical)
        split.addWidget(upper)
        split.addWidget(self.build_table())
        split.setSizes([540, 290])
        split.setStretchFactor(0, 1)
        outer.addWidget(split, 1)

        self.clip_arrived.connect(self.on_clip_arrived)
        self.measured.connect(self.on_measured)
        self.clip_loaded.connect(self.on_clip_loaded)
        self.training_text.connect(self.busy.setText)
        self.training_done.connect(self.on_training_done)
        self.player_timer = QTimer(self)
        self.player_timer.timeout.connect(self.play_step)
        self.live_timer = QTimer(self)
        self.live_timer.timeout.connect(self.refresh_live)
        self.live_timer.start(200)
        self.list_timer = QTimer(self)
        self.list_timer.timeout.connect(self.refresh_list)
        self.list_timer.start(2000)
        self.refresh_list()
        if self.table.rowCount():
            self.table.selectRow(0)

    # ------------------------------------------------------------------ Aufbau

    def build_sidebar(self, boxes):
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 6, 0)
        for box in boxes:
            column.addWidget(box)
        live_box = QGroupBox("Live-Bild")
        live = QVBoxLayout(live_box)
        self.live = QCheckBox("Live-Bild übertragen")
        self.live.setChecked(self.settings.phone_live_view)
        self.live.toggled.connect(self.live_toggled)
        self.no_camera = QLabel("Kein Handy verbunden", wordWrap=True)
        self.no_camera.setStyleSheet(f"color: {SOFT}")
        live.addWidget(self.live)
        live.addWidget(self.no_camera)
        self.cameras = {role: LiveCamera(role, self) for role in sorted(CAMERAS)}
        for camera in self.cameras.values():
            live.addWidget(camera)
        column.insertWidget(1, live_box)
        column.addStretch(1)
        area = QScrollArea()
        area.setWidget(content)
        area.setWidgetResizable(True)
        area.setFixedWidth(318)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return area

    def button(self, text, action, tip="", checkable=False):
        button = QPushButton(text)
        button.setToolTip(tip)
        button.setCheckable(checkable)
        button.setFocusPolicy(Qt.NoFocus)
        (button.toggled if checkable else button.clicked).connect(action)
        return button

    def build_player(self):
        box = QGroupBox("Video")
        layout = QVBoxLayout(box)
        self.video = VideoView()
        self.video.turns = self.settings.phone_video_turns
        self.video.clicked.connect(self.video_clicked)
        layout.addWidget(self.video, 1)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.valueChanged.connect(self.show_frame)
        self.position = QLabel("")
        self.position.setMinimumWidth(170)
        row = QHBoxLayout()
        row.addWidget(self.slider, 1)
        row.addWidget(self.position)
        layout.addLayout(row)

        row = QHBoxLayout()
        self.camera_choice = QComboBox()
        self.camera_choice.setFocusPolicy(Qt.NoFocus)
        self.camera_choice.activated.connect(lambda: self.open_shot(self.folder, self.camera_choice.currentText()))
        self.play_button = self.button("▶", self.play_toggled, "Abspielen (Leertaste)", True)
        self.speed = QComboBox()
        self.speed.setFocusPolicy(Qt.NoFocus)
        for label, factor in (("1/30", 30), ("1/16", 16), ("1/8", 8), ("1/4", 4), ("1/1", 1)):
            self.speed.addItem(label, factor)
        self.speed.setCurrentIndex(1)
        self.speed.setToolTip("Zeitlupe")
        self.speed.currentIndexChanged.connect(lambda: self.play_toggled(self.play_button.isChecked()))
        self.near = self.button("Nah", self.zoom_toggled, "Nur den Bereich um den Ball zeigen", True)
        self.near.setChecked(True)
        self.gain = QSlider(Qt.Horizontal)
        self.gain.setFocusPolicy(Qt.NoFocus)
        self.gain.setRange(10, 60)
        self.gain.setValue(20)
        self.gain.setFixedWidth(70)
        self.gain.setToolTip("Bild aufhellen")
        self.gain.valueChanged.connect(self.gain_changed)
        self.whole = self.button("Alles", lambda: self.load_clip(whole=True), "Alle Bilder des Clips laden")
        for widget in (self.camera_choice, self.button("◀", lambda: self.step(-1), "Bild zurück (Pfeil links)"),
                       self.play_button, self.button("▶|", lambda: self.step(1), "Bild vor (Pfeil rechts)"), self.speed,
                       self.button("Treffer", self.go_to_impact, "Zum Treffmoment springen (Pos1)"), self.near,
                       self.button("Drehen", self.rotate, "Ansicht um 90° drehen"), QLabel("Hell"), self.gain, self.whole):
            row.addWidget(widget)
        row.addStretch(1)
        layout.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Setzen:"))
        self.tools = QButtonGroup(self)
        self.tools.setExclusive(False)
        for name, text, tip in (
                ("kopf", "Kopf", "Mitte des Schlägerkopfs anklicken, die Ansicht springt dann ein Bild weiter"),
                ("ball", "Ball", "Den ruhenden Ball anklicken"),
                ("ballflug", "Ballflug", "Den Ball nach dem Treffer in zwei Bildern anklicken")):
            tool = self.button(text, lambda _: None, tip, True)
            tool.setProperty("werkzeug", name)
            tool.clicked.connect(lambda checked, t=tool: self.tool_chosen(t, checked))
            self.tools.addButton(tool)
            row.addWidget(tool)
        for text, action, tip in (
                ("Treffer hier", self.set_impact, "Dieses Bild ist das erste nach dem Treffmoment"),
                ("Punkt weg", self.delete_point, "Schlägerkopf in diesem Bild entfernen (Entf)"),
                ("Zurücksetzen", self.reset_marks, "Alle Korrekturen dieses Clips verwerfen")):
            row.addWidget(self.button(text, action, tip))
        row.addStretch(1)
        self.confirm = self.button("✓ Stimmt", self.confirm_heads,
                                   "Die goldenen Punkte übernehmen, das Modell lernt daraus")
        self.confirm.setProperty("wichtig", True)
        row.addWidget(self.confirm)
        layout.addLayout(row)
        for key, action in ((Qt.Key_Left, lambda: self.step(-1)), (Qt.Key_Right, lambda: self.step(1)),
                            (Qt.Key_Space, self.play_button.toggle), (Qt.Key_Home, self.go_to_impact),
                            (Qt.Key_Delete, self.delete_point)):
            shortcut = QShortcut(QKeySequence(key), self.video)
            shortcut.activated.connect(action)
        self.video.setFocusPolicy(Qt.StrongFocus)
        return box

    def build_comparison(self):
        box = QGroupBox("Vergleich mit dem Garmin R10")
        layout = QVBoxLayout(box)
        self.compare = QTableWidget(len(TARGETS), 5)
        self.compare.setHorizontalHeaderLabels(["Wert", "R10", "Modell", "Abw.", "Direkt"])
        self.compare.horizontalHeaderItem(2).setToolTip(
            "Vorhersage aus dem Video. War der Schlag beim Lernen dabei, steht hier der Wert eines Modells ohne ihn.")
        self.compare.horizontalHeaderItem(4).setToolTip(
            "Direkt im Bild gemessen, nur bei seitlicher Kamera. Der Ball dient als Maßstab.")
        self.compare.verticalHeader().hide()
        self.compare.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.compare.setSelectionMode(QAbstractItemView.NoSelection)
        self.compare.setFocusPolicy(Qt.NoFocus)
        self.compare.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.compare.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.compare.verticalHeader().setDefaultSectionSize(29)
        self.compare.setFixedHeight(29 * len(TARGETS) + 34)
        layout.addWidget(self.compare)
        self.details = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.details.setStyleSheet(f"color: {SOFT}")
        layout.addWidget(self.details)

        form = QGridLayout()
        self.club = QComboBox(editable=True)
        self.club.addItems(["", *LOFTS])
        self.club.lineEdit().editingFinished.connect(self.save_club)
        self.club.activated.connect(lambda _: self.save_club())
        self.ball_type = QComboBox()
        for value, label in BALL_TYPES.items():
            self.ball_type.addItem(label, value)
        self.ball_type.activated.connect(lambda _: self.annotate(ball_type=self.ball_type.currentData()))
        self.note = QLineEdit(placeholderText="z. B. dünn getroffen")
        self.note.editingFinished.connect(self.save_note)
        self.use = QCheckBox("Zum Lernen verwenden")
        self.use.toggled.connect(lambda on: self.annotate(training=on))
        self.misshit = QCheckBox("Misshit")
        self.misshit.setToolTip("Misshits zählen beim Lernen der R10-Werte nicht mit")
        self.misshit.toggled.connect(self.save_misshit)
        for i, (label, widget) in enumerate((("Schläger", self.club), ("Balltyp", self.ball_type), ("Notiz", self.note))):
            form.addWidget(QLabel(label), i, 0)
            form.addWidget(widget, i, 1)
        checks = QHBoxLayout()
        checks.addWidget(self.use)
        checks.addWidget(self.misshit)
        checks.addStretch(1)
        form.addLayout(checks, 3, 0, 1, 2)
        form.setColumnStretch(1, 1)
        layout.addLayout(form)
        layout.addStretch(1)
        area = QScrollArea()
        area.setWidget(box)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setMinimumWidth(360)
        return area

    def build_table(self):
        box = QGroupBox("Schläge")
        layout = QVBoxLayout(box)
        layout.setSpacing(6)
        row = QHBoxLayout()
        self.follow = QCheckBox("Neuen Schlag sofort zeigen")
        self.follow.setChecked(True)
        self.busy = QLabel("")
        self.busy.setStyleSheet(f"color: {SOFT}")
        self.train_button = self.button("Neu lernen", self.train,
                                        "Schlägerkopf-Erkennung und Rechenmodell aus allen Schlägen neu lernen")
        self.train_button.setProperty("wichtig", True)
        row.addWidget(self.follow)
        row.addWidget(self.busy, 1)
        row.addWidget(self.button("Ordner öffnen", self.open_folder))
        row.addWidget(self.train_button)
        layout.addLayout(row)
        heads = ["Zeit", "Schläger", "Ball", "Auslöser", "Kamera", "Erkennung"]
        for label in TABLE_TARGETS.values():
            heads += [label, "Modell"]
        heads += ["Lernen", "Hinweis"]
        self.table = QTableWidget(0, len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(27)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self.row_selected)
        self.table.setMinimumHeight(110)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.table)
        return box

    # ------------------------------------------------------------------ Handys

    def live_toggled(self, on):
        self.settings.phone_live_view = on
        self.settings.save()

    def send_focus(self, role, x=0.5, y=0.5, auto=False):
        capture = self.capture_getter()
        if capture and capture.send_focus(role, x, y, auto):
            self.log.emit(f"Kamera {role}: " + ("Autofokus" if auto else f"Fokus auf ({x:.2f}, {y:.2f})"))

    def refresh_live(self):
        if not self.isVisible():
            return
        capture = self.capture_getter()
        details = {status.get("role"): status for status in capture.phone_details()} if capture else {}
        if details and self.live.isChecked() and time.time() - self.last_preview > 2:
            self.last_preview = time.time()
            capture.request_preview()
        self.no_camera.setVisible(not details)
        for role, camera in self.cameras.items():
            camera.refresh(details.get(role), capture.latest_preview(role) if capture else None, self.live.isChecked())

    def clip_ready(self, folder, role):
        """Aus dem Upload-Thread: neuer Clip ist gespeichert."""
        self.clip_arrived.emit(str(folder), role)

    def on_clip_arrived(self, folder, role):
        self.arrived.add((folder, role))
        self.refresh_list()
        self.queue_measure(folder, role)
        if self.follow.isChecked():
            self.select_shot(folder, role)

    # ------------------------------------------------------------------ Schlagliste

    def refresh_list(self, force=False):
        folders = shot_folders(self.root)
        signature = []
        for folder in folders:
            stamps = [path.stat().st_mtime_ns if path.is_file() else 0 for path in
                      (folder / "shot.json", folder / "annotation.json", *(folder / f"{r}.mp4" for r in sorted(CAMERAS)))]
            signature.append((folder.name, *stamps))
        if signature == self.signature and not force:
            return
        self.signature = signature
        shots = {str(folder): effective_shot(folder) for folder in folders}
        self.shots = dict(sorted(shots.items(), key=lambda item: item[1]["zeit"] or "", reverse=True))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.shots))
        for row, folder in enumerate(self.shots):
            self.fill_row(row, folder)
            if folder == self.folder:
                self.table.selectRow(row)
        self.table.blockSignals(False)
        for folder, shot in self.shots.items():
            for cam in shot["kameras"]:
                if current_measurement(folder, cam) is None:
                    self.queue_measure(folder, cam)

    def fill_row(self, row, folder):
        shot = self.shots[folder]
        cam = self.cam if folder == self.folder and self.cam in shot["kameras"] else (shot["kameras"] or [None])[0]
        result = current_measurement(folder, cam) if cam else None
        guess = self.model.predict(shot, result) if result else {}
        goals = self.model.info(cam).get("ziele", {}) if cam else {}
        when = ""
        if shot["zeit"]:
            try:
                when = datetime.fromisoformat(shot["zeit"]).astimezone().strftime("%d.%m. %H:%M:%S")
            except ValueError:
                pass
        sources = [head["quelle"] for head in (result or {}).get("kopf", {}).values()]
        head = "–" if not sources else "geprüft" if (result.get("bestaetigt") or "hand" in sources) else \
            "Modell" if "modell" in sources else "Vorschlag"
        cells = [(when, folder), (shot["schlaeger"] or "–", None), (BALL_TYPES.get(shot["balltyp"], "–"), None),
                 (TRIGGERS.get(shot["quelle"], "–"), None), (", ".join(shot["kameras"]) or "kein Clip", None),
                 (head, GREEN if head == "geprüft" else None)]
        for key in TABLE_TARGETS:
            cells.append((show_value(shot["r10"].get(key)), None))
            useful = goals.get(key, {}).get("urteil") == "brauchbar"
            cells.append((show_value(guess.get(key)), GOLD if useful else "#8FA79D"))
        used = "Misshit" if shot["misshit"] else "ja" if shot["training"] else "nein"
        note = shot["notiz"] or (result or {}).get("hinweis", "wird ausgewertet …" if cam else "")
        cells += [(used, None if used == "ja" else YELLOW), (note, None)]
        for column, (text, extra) in enumerate(cells):
            item = QTableWidgetItem(text)
            if column == 0:
                item.setData(Qt.UserRole, extra)
            elif extra:
                item.setForeground(QColor(extra))
            if 6 <= column < 6 + 2 * len(TABLE_TARGETS):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, column, item)

    def refresh_row(self, folder):
        if folder in self.shots:
            self.table.blockSignals(True)
            self.fill_row(list(self.shots).index(folder), folder)
            self.table.blockSignals(False)

    def row_selected(self):
        items = self.table.selectedItems()
        if items:
            self.open_shot(self.table.item(items[0].row(), 0).data(Qt.UserRole))

    def select_shot(self, folder, cam=None):
        if folder not in self.shots:
            return
        self.table.blockSignals(True)
        self.table.selectRow(list(self.shots).index(folder))
        self.table.blockSignals(False)
        self.open_shot(folder, cam)

    def open_shot(self, folder, cam=None):
        if folder not in self.shots:
            return
        self.play_button.setChecked(False)
        cameras = self.shots[folder]["kameras"]
        self.folder = folder
        self.cam = cam if cam in cameras else (cameras or [None])[0]
        self.camera_choice.clear()
        self.camera_choice.addItems(cameras)
        self.camera_choice.setCurrentText(self.cam or "")
        self.camera_choice.setVisible(len(cameras) > 1)
        self.result = current_measurement(folder, self.cam) if self.cam else None
        self.fill_details()
        self.loaded_range = None
        self.load_id += 1  # ein noch laufendes Laden gehoert zum vorigen Schlag
        if self.cam is None:
            self.video.clear("Zu diesem Schlag gibt es noch kein Video")
        elif self.result is None:
            self.video.clear("Clip wird ausgewertet …")
            self.queue_measure(folder, self.cam)
        else:
            self.load_clip()

    # ------------------------------------------------------------------ Auswertung

    def queue_measure(self, folder, cam, quick=False):
        key = (folder, cam)
        if key in self.waiting or self.closing:
            return
        self.waiting.add(key)
        self.show_busy()

        def run():
            result = None
            try:
                self.waiting.discard(key)  # Aenderungen ab jetzt loesen eine neue Auswertung aus
                detector = self.model.detector(cam)
                result = remeasure(folder, cam, detector) if quick else measure(folder, cam, detector)
            except Exception as error:  # ein kaputter Clip darf den Connector nicht stoppen
                logging.exception("Clip konnte nicht ausgewertet werden")
                result = {"fehler": str(error)}
            if not self.closing:
                self.measured.emit(folder, cam, result)

        self.worker.submit(run)

    def show_busy(self):
        if not self.training:
            count = len(self.waiting)
            self.busy.setText(f"{count} Clip{'s' if count != 1 else ''} in Auswertung …" if count else "")

    def on_measured(self, folder, cam, result):
        self.show_busy()
        if (folder, cam) in self.arrived:
            self.arrived.discard((folder, cam))
            self.clip_measured.emit(folder, cam, result)
        if result and result.get("fehler"):
            self.log.emit(f"Clip {Path(folder).name[-8:]} ({cam}) nicht auswertbar: {result['fehler']}")
            if (folder, cam) == (self.folder, self.cam):
                self.video.clear(f"Clip nicht auswertbar: {result['fehler']}")
            return
        self.refresh_row(folder)
        if (folder, cam) != (self.folder, self.cam):
            return
        self.result = result
        self.fill_details()
        if self.loaded_range is None:
            self.load_clip()
        else:
            self.video.result = result
            self.video.update()
            self.show_position()

    # ------------------------------------------------------------------ Video

    def load_clip(self, whole=False):
        if not self.folder or not self.cam:
            return
        folder, cam = Path(self.folder), self.cam
        meta = read_json(folder / f"{cam}.json", {})
        if not meta.get("dur"):
            self.video.clear("Zu diesem Clip fehlen die Metadaten")
            return
        fps = recorded_fps(meta)
        first, last, total = search_window(folder, meta)
        impact_frame = (self.result or {}).get("treffer_bild")
        if whole:
            first, last = 0, total
        elif impact_frame is not None:
            first, last = max(0, impact_frame - frames(450, fps)), min(total, impact_frame + frames(250, fps))
        self.load_id += 1
        number = self.load_id
        if whole or not self.video.jpegs:
            self.video.clear("Video wird geladen …")

        def run():
            jpegs = []
            try:
                cap = cv2.VideoCapture(str(folder / f"{cam}.mp4"))
                cap.set(cv2.CAP_PROP_POS_FRAMES, first)
                while len(jpegs) < last - first and number == self.load_id and not self.closing:
                    ok, image = cap.read()
                    if not ok:
                        break
                    jpegs.append(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])[1])
                cap.release()
            except Exception:
                logging.exception("Video konnte nicht geladen werden")
            if not self.closing:
                self.clip_loaded.emit(number, jpegs, first)

        self.loader.submit(run)

    def on_clip_loaded(self, number, jpegs, first):
        if number != self.load_id:
            return
        if not jpegs:
            self.video.clear("Das Video lässt sich nicht lesen")
            return
        self.loaded_range = (first, first + len(jpegs) - 1)
        self.video.result = self.result
        self.video.set_clip(jpegs, first)
        self.slider.blockSignals(True)
        self.slider.setRange(*self.loaded_range)
        self.slider.blockSignals(False)
        impact_frame = (self.result or {}).get("treffer_bild")
        self.go_to(impact_frame if impact_frame is not None else first)

    def go_to(self, frame):
        if self.slider.value() == frame:
            self.show_frame(frame)
        self.slider.setValue(frame)

    def show_frame(self, frame):
        if self.loaded_range:
            self.video.show_frame(frame)
            self.show_position()

    def show_position(self):
        impact_frame = (self.result or {}).get("treffer_bild")
        text = f"Bild {self.video.frame}"
        if impact_frame is not None:
            offset = self.video.frame - impact_frame
            text += f" · {offset:+d} · {offset * 1000 / self.result['fps']:+.1f} ms"
        self.position.setText(text)

    def step(self, amount):
        self.play_button.setChecked(False)
        self.slider.setValue(self.slider.value() + amount)

    def go_to_impact(self):
        if self.result and self.result.get("treffer_bild") is not None:
            self.go_to(self.result["treffer_bild"])

    def play_toggled(self, on):
        self.play_button.setText("❚❚" if on else "▶")
        if not on or not self.loaded_range:
            self.player_timer.stop()
            return
        fps, slow = (self.result or {}).get("fps", 240), self.speed.currentData()
        shown = min(30.0, fps / slow)
        self.play_skip = max(1, round(fps / slow / shown))
        self.player_timer.start(int(1000 / shown))

    def play_step(self):
        following = self.slider.value() + self.play_skip
        self.slider.setValue(following if following <= self.slider.maximum() else self.slider.minimum())

    def zoom_toggled(self, on):
        self.video.near = on
        self.video.update()

    def gain_changed(self, value):
        self.video.gain = value / 10
        self.video.update()

    def rotate(self):
        self.video.turns = (self.video.turns + 1) % 4
        self.settings.phone_video_turns = self.video.turns
        self.settings.save()
        self.video.update()

    # ------------------------------------------------------------------ Korrigieren

    def tool_chosen(self, tool, checked):
        for other in self.tools.buttons():
            if other is not tool:
                other.setChecked(False)
        self.video.setCursor(Qt.CrossCursor if checked else Qt.ArrowCursor)
        impact_frame = (self.result or {}).get("treffer_bild")
        if checked and impact_frame is not None:
            self.play_button.setChecked(False)
            name = tool.property("werkzeug")
            if name == "kopf" and not -6 <= self.video.frame - impact_frame <= -1:
                self.go_to(impact_frame - 4)
            elif name == "ballflug" and self.video.frame < impact_frame:
                self.go_to(impact_frame)

    def tool(self):
        return next((t.property("werkzeug") for t in self.tools.buttons() if t.isChecked()), None)

    def marks_path(self):
        return Path(self.folder) / f"marken-{self.cam}.json"

    def change_marks(self, change, quick=False):
        """Korrektur speichern und den Clip neu messen (quick = ohne das Video neu zu lesen)."""
        if not self.folder or not self.cam or self.training:
            if self.training:
                self.busy.setText("Bitte warten, bis das Lernen fertig ist")
            return
        marks = read_json(self.marks_path(), {})
        change(marks)
        write_json(self.marks_path(), marks)
        self.queue_measure(self.folder, self.cam, quick)

    def video_clicked(self, x, y):
        self.video.setFocus()
        name, frame = self.tool(), self.video.frame
        if name == "ball":
            self.mark_ball(x, y)
            return
        if name is None:
            return
        impact_frame = (self.result or {}).get("treffer_bild")
        if impact_frame is None:
            self.busy.setText("Zuerst Ball und Treffer setzen")
            return
        offset = frame - impact_frame
        if name == "kopf" and not -6 <= offset <= -1:
            self.busy.setText("Schlägerkopf nur in den 6 Bildern vor dem Treffer setzen")
            return
        if name == "ballflug" and not -1 <= offset <= 4:
            self.busy.setText("Ball im Flug nur in den ersten Bildern nach dem Treffer setzen")
            return
        point = [round(x, 1), round(y, 1)]
        self.change_marks(lambda marks: marks.setdefault(name, {}).update({str(frame): point}), quick=name == "kopf")
        if name == "kopf" and offset < -1 or name == "ballflug" and offset < 1:
            self.step(1)

    def mark_ball(self, x, y):
        # Groesse am ruhenden Ball messen: kurz vor dem Treffer verdeckt ihn schon der Schlaeger
        impact_frame, frame = (self.result or {}).get("treffer_bild"), self.video.frame
        if impact_frame is not None:
            frame = max(self.video.first, min(frame, impact_frame - 30))
        image = cv2.imdecode(self.video.jpegs[frame - self.video.first], cv2.IMREAD_COLOR)
        known = (self.result or {}).get("ball") or read_json(self.root / f"kamera-{self.cam}.json", {}).get("ball")
        ball = estimate_ball(image, x, y, known[2] if known else image.shape[1] * 0.03)
        write_json(self.root / f"kamera-{self.cam}.json", {"ball": ball})  # Starthilfe fuer weitere Clips
        self.change_marks(lambda marks: marks.update(ball=ball))

    def set_impact(self):
        if self.loaded_range:
            frame = self.video.frame
            self.change_marks(lambda marks: marks.update(treffer=frame))

    def delete_point(self):
        if self.loaded_range:
            frame = str(self.video.frame)
            self.change_marks(lambda marks: marks.setdefault("kopf", {}).update({frame: None}), quick=True)

    def reset_marks(self):
        if self.folder and self.cam and not self.training and self.marks_path().is_file():
            if QMessageBox.question(self, "Korrekturen verwerfen",
                                    "Alle Korrekturen dieses Clips verwerfen?") == QMessageBox.Yes:
                self.change_marks(lambda marks: marks.clear())

    def confirm_heads(self):
        if not self.result or not self.result.get("kopf"):
            self.busy.setText("Hier ist kein Schlägerkopf erkannt. Bitte von Hand setzen.")
            return
        (bx, by, diam), start = self.result["ball"], self.result["treffer_bild"]
        points = {str(start + int(k)): [round(bx + h["x"] * diam, 1), round(by + h["y"] * diam, 1)]
                  for k, h in self.result["kopf"].items() if int(k) >= -4 or h["quelle"] != "vorschlag"}

        def change(marks):
            kept = {k: v for k, v in marks.get("kopf", {}).items() if v is None}
            marks.update(kopf={**kept, **points}, bestaetigt=True, treffer=start)

        self.change_marks(change, quick=True)

    # ------------------------------------------------------------------ Angaben zum Schlag

    def annotate(self, **changes):
        if self.filling or not self.folder:
            return
        update_annotation(self.folder, **changes)
        self.shots[self.folder] = effective_shot(self.folder)
        self.refresh_row(self.folder)
        self.fill_details()

    def save_club(self):
        if self.filling or not self.folder:
            return
        text = self.club.currentText().strip()
        club = club_code(text)
        if text and not club:
            self.busy.setText("Schläger bitte als Kürzel, z. B. I7")
        elif club != self.shots[self.folder]["schlaeger"]:
            self.annotate(club=club)

    def save_note(self):
        if self.folder and self.note.text().strip() != self.shots[self.folder]["notiz"]:
            self.annotate(note=self.note.text().strip()[:300])

    def save_misshit(self, on):
        if self.filling or not self.folder:
            return
        if on and not self.shots[self.folder]["schlaeger"]:
            self.busy.setText("Für einen Misshit zuerst den Schläger wählen")
            self.fill_details()
            return
        self.annotate(outcome="misshit" if on else "unmarked", club=self.shots[self.folder]["schlaeger"])

    def fill_details(self):
        shot, result = self.shots.get(self.folder), self.result
        if not shot:
            return
        self.filling = True
        self.club.setCurrentText(shot["schlaeger"] or "")
        self.ball_type.setCurrentIndex(max(0, self.ball_type.findData(shot["balltyp"])))
        self.note.setText(shot["notiz"])
        self.use.setChecked(shot["training"])
        self.misshit.setChecked(shot["misshit"])
        self.filling = False
        guess = self.model.predict(shot, result) if result else {}
        direct = (result or {}).get("direkt", {})
        goals = self.model.info(self.cam).get("ziele", {}) if self.cam else {}
        self.compare.setColumnHidden(4, self.cam != "seitlich")
        for row, (key, (name, unit, _)) in enumerate(TARGETS.items()):
            goal, r10 = goals.get(key, {}), shot["r10"].get(key)
            useful = goal.get("urteil") in ("brauchbar", "Tendenz")
            gap = guess[key] - r10 if key in guess and isinstance(r10, (int, float)) else None
            tip = f"{goal['urteil']}: im Schnitt ±{goal['fehler']:.1f} {unit} daneben" if "fehler" in goal \
                else "Noch nicht gelernt"
            colors = (CREAM, CREAM, GOLD if useful else "#8FA79D", self.gap_color(gap, goal), CREAM)
            texts = (f"{name} ({unit})", show_value(r10, unit), show_value(guess.get(key), unit),
                     "–" if gap is None else f"{gap:+.0f}" if unit == "rpm" else f"{gap:+.1f}",
                     show_value(direct.get(key), unit))
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setForeground(QColor(colors[column]))
                item.setToolTip(tip)
                if column:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.compare.setItem(row, column, item)
        self.details.setText(self.details_text(shot, result, goals))

    @staticmethod
    def gap_color(gap, goal):
        if gap is None or "fehler_durchschnitt" not in goal:
            return SOFT
        size = abs(gap) / max(goal["fehler_durchschnitt"], 1e-6)
        return GREEN if size < 0.5 else YELLOW if size < 1.2 else RED

    def details_text(self, shot, result, goals):
        lines = []
        if not shot["r10"]:
            lines.append("Keine R10-Werte zu diesem Schlag" + (" (Luftball)" if shot["balltyp"] == "foam" else ""))
        if result:
            shutter = f"1/{1e6 / result['verschluss_us']:.0f} s" if result.get("verschluss_us") else "unbekannt"
            lines.append(f"{result['fps']:.0f} fps · Verschluss {shutter} · ISO {result.get('iso') or '?'} · "
                         f"Helligkeit {result.get('helligkeit', 0):.0f}/255")
            if result.get("ball"):
                line = f"Ball {result['ball'][2]:.0f} px"
                if result.get("r10_latenz_ms") is not None and shot["quelle"] == "garmin_r10":
                    line += f" · R10 meldete {result['r10_latenz_ms']} ms nach dem Treffer"
                lines.append(line)
            if result.get("hinweis"):
                lines.append(f"<span style='color:{YELLOW}'>{result['hinweis']}</span>")
        if goals and not any(goal.get("urteil") in ("brauchbar", "Tendenz") for goal in goals.values()):
            lines.append("Graue Modellwerte sind noch nicht belastbar, das Modell braucht mehr Schläge.")
        return "<br>".join(lines)

    # ------------------------------------------------------------------ Lernen

    def train(self):
        if self.training:
            return
        self.training = True
        self.train_button.setEnabled(False)
        self.busy.setText("Modell lernt …")

        def run():
            entries, error = None, None
            try:
                entries = self.model.train(self.training_text.emit)
            except Exception as problem:
                logging.exception("Modell konnte nicht gelernt werden")
                error = str(problem)
            if not self.closing:
                self.training_done.emit(entries, error)

        self.worker.submit(run)

    def on_training_done(self, entries, error):
        self.training = False
        self.train_button.setEnabled(True)
        if error:
            text = f"Lernen fehlgeschlagen: {error}"
        elif not entries:
            text = "Noch keine Clips zum Lernen vorhanden"
        else:
            parts = []
            for cam, entry in entries.items():
                goals = entry["ziele"].values()
                good = sum(goal.get("urteil") == "brauchbar" for goal in goals)
                count = max((goal["anzahl"] for goal in goals), default=0)
                parts.append(f"{cam}: Kopf aus {entry['gelernt_aus']} geprüften Schlägen, Werte aus {count} "
                             f"R10-Schlägen, {good} von {len(TARGETS)} brauchbar")
            text = "Gelernt. " + " · ".join(parts)
        self.busy.setText(text)
        self.log.emit(text)
        self.refresh_list(force=True)
        if self.folder and self.cam:
            self.result = current_measurement(self.folder, self.cam)
            self.video.result = self.result
            self.video.update()
            self.fill_details()
        self.model_changed.emit()

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(self.folder or self.root)))

    def shutdown(self):
        self.closing = True
        for timer in (self.player_timer, self.live_timer, self.list_timer):
            timer.stop()
        self.worker.shutdown(wait=False, cancel_futures=True)
        self.loader.shutdown(wait=False, cancel_futures=True)


def estimate_ball(image, x, y, expected):
    """Ballmitte und Durchmesser rund um einen Klick bestimmen, sonst Klickpunkt und erwartete Groesse."""
    found = find_ball(image, hint=(x, y, expected))  # gleiche Messung wie bei der Automatik
    if found and np.hypot(found[1][0] - x, found[1][1] - y) < expected:
        return [round(float(v), 1) for v in (*found[1], found[2])]
    gray = to_gray(image, is_colored(image, (x, y, expected)))
    reach = int(max(12, expected * 1.6))
    x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
    patch = cv2.GaussianBlur(gray[y0:int(y) + reach, x0:int(x) + reach], (3, 3), 0)
    level = (float(np.median(patch)) + float(patch.max())) / 2
    n, labels, stats, centers = cv2.connectedComponentsWithStats((patch > level).astype(np.uint8))
    best = min(range(1, n), key=lambda i: np.hypot(centers[i][0] + x0 - x, centers[i][1] + y0 - y), default=None)
    if best is not None:
        size, (cx, cy) = max(stats[best][2:4]), centers[best]
        if 0.5 * expected < size < 2 * expected and np.hypot(cx + x0 - x, cy + y0 - y) < expected:
            return [round(float(cx + x0), 1), round(float(cy + y0), 1), round(float(size), 1)]
    return [round(x, 1), round(y, 1), round(float(expected), 1)]
