"""Debugger fuer die Handy-Schlagerkennung: Live-Bild, Kamerastatus und Auswertung jedes Clips.

Oben das Live-Bild jeder Kamera (ca. 5 Bilder/s, solange das Fenster offen ist) mit Helligkeit und
erkanntem Ball; ein Klick ins Bild stellt die Kamera dort fest scharf. Darunter die Liste der
Schlaege: Jeder neue Clip wird automatisch ausgewertet (Kontaktbogen + Messwerte neben den
R10-Werten), aeltere Schlaege werden beim Anklicken ausgewertet. Ergebnisse liegen als
debug-<kamera>.jpg/.json im Schlagordner.
"""
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from src.phone_capture import CAMERAS
from src.shot_analysis import analyze, live_check

ROWS = [
    ("Kamera", None), ("fps", "fps"), ("Auflösung", "aufloesung"), ("Verschluss", "verschluss"), ("ISO", "iso"),
    ("Helligkeit (0–255)", "helligkeit"), ("Ball im Bild (px)", "ball_px"), ("Treffer im Clip (s)", "treffer_s"),
    ("Auslöser nach Treffer (ms)", "r10_latenz_ms"), ("Ballstreifen (Balldurchm.)", "ballspur_d"),
    ("Ballstreifen-Winkel im Bild (°)", "ballspur_winkel"), ("Hinweis", "hinweis"),
    ("R10", None), ("Schläger", "schlaeger"), ("Balltyp", "balltyp"), ("Schlägerkopf (mph)", "club_speed"),
    ("Ball (mph)", "speed"), ("VLA (°)", "vla"), ("HLA (°)", "hla"), ("Schwungbahn (°)", "path"),
    ("Eintreffwinkel (°)", "angle_of_attack"),
]


def to_pixmap(image_bgr):
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())


class ClickImage(QLabel):
    """Bild, das Klicks als relative Position (0..1) im angezeigten Bild meldet."""
    clicked = Signal(float, float)

    def __init__(self, text):
        super().__init__(text)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setStyleSheet("background:#111; color:#aaa")
        self.source = None

    def show_pixmap(self, pixmap):
        self.source = pixmap
        self.setPixmap(pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.source is not None:
            self.setPixmap(self.source.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def mousePressEvent(self, event):
        shown = self.pixmap()
        if shown is None or shown.isNull():
            return
        offset = QPoint((self.width() - shown.width()) // 2, (self.height() - shown.height()) // 2)
        pos = event.position().toPoint() - offset
        if 0 <= pos.x() < shown.width() and 0 <= pos.y() < shown.height():
            self.clicked.emit(pos.x() / shown.width(), pos.y() / shown.height())


class CameraPanel(QGroupBox):
    def __init__(self, role, window):
        super().__init__(f"Kamera {role}")
        self.role = role
        self.window = window
        self.image = ClickImage("kein Live-Bild")
        self.image.clicked.connect(self.focus_at)
        self.info = QLabel("nicht verbunden")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        auto = QPushButton("Autofokus")
        auto.clicked.connect(lambda: self.window.send_focus(self.role, auto=True))
        layout = QVBoxLayout(self)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.info)
        layout.addWidget(auto)
        self.shown_at = 0.0
        self.brightness = None

    def focus_at(self, x, y):
        self.window.send_focus(self.role, x, y)


class DebugWindow(QWidget):
    analysis_done = Signal(str, str, object)
    clip_arrived = Signal(str, str)
    log_line = Signal(str)

    def __init__(self, capture_getter, shots_root, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("Debugger – Handy-Schlagerkennung")
        self.resize(1400, 950)
        self.capture_getter = capture_getter
        self.shots_root = Path(shots_root)
        self.running = set()
        self.last_preview_request = 0.0

        self.live = QCheckBox("Live-Bild")
        self.live.setChecked(True)
        refresh = QPushButton("Liste neu laden")
        refresh.clicked.connect(self.reload_shots)
        reanalyze = QPushButton("Schlag neu auswerten")
        reanalyze.clicked.connect(lambda: self.show_selected(force=True))
        open_folder = QPushButton("Ordner öffnen")
        open_folder.clicked.connect(self.open_folder)
        top = QHBoxLayout()
        for widget in (self.live, refresh, reanalyze, open_folder):
            top.addWidget(widget)
        top.addStretch(1)
        hint = QLabel("Klick ins Live-Bild = dort scharfstellen")
        hint.setStyleSheet("color:#888")
        top.addWidget(hint)

        cams = QWidget()
        cam_layout = QHBoxLayout(cams)
        cam_layout.setContentsMargins(0, 0, 0, 0)
        self.panels = {role: CameraPanel(role, self) for role in sorted(CAMERAS)}
        for panel in self.panels.values():
            cam_layout.addWidget(panel)

        self.shot_list = QListWidget()
        self.shot_list.currentItemChanged.connect(lambda *_: self.show_selected())
        self.sheet = ClickImage("Noch kein Schlag ausgewählt")
        self.values = QTableWidget(len(ROWS), 1)
        self.values.setVerticalHeaderLabels([label for label, _ in ROWS])
        self.values.horizontalHeader().setVisible(False)
        self.values.horizontalHeader().setStretchLastSection(True)
        self.values.setMinimumWidth(330)
        self.values.verticalHeader().setDefaultSectionSize(22)
        self.values.setWordWrap(False)
        shot_area = QSplitter()
        shot_area.addWidget(self.shot_list)
        shot_area.addWidget(self.sheet)
        shot_area.addWidget(self.values)
        shot_area.setSizes([260, 760, 360])

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(500)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(cams)
        splitter.addWidget(shot_area)
        splitter.addWidget(self.log)
        splitter.setSizes([420, 420, 110])
        layout = QGridLayout(self)
        layout.addLayout(top, 0, 0)
        layout.addWidget(splitter, 1, 0)

        self.analysis_done.connect(self.analysis_finished)
        self.clip_arrived.connect(self.on_clip_arrived)
        self.log_line.connect(self.add_log)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)
        self.reload_shots()

    # ------------------------------------------------------------------ Live

    def capture(self):
        return self.capture_getter()

    def send_focus(self, role, x=0.5, y=0.5, auto=False):
        capture = self.capture()
        if capture and capture.send_focus(role, x, y, auto):
            self.add_log(f"Kamera {role}: " + ("Autofokus" if auto else f"Fokus fest auf ({x:.2f}, {y:.2f})"))
        else:
            self.add_log(f"Kamera {role} ist nicht verbunden")

    def tick(self):
        if not self.isVisible():
            return
        capture = self.capture()
        details = {status.get("role"): status for status in capture.phone_details()} if capture else {}
        now = time.time()
        if capture and self.live.isChecked() and details and now - self.last_preview_request > 2:
            self.last_preview_request = now
            capture.request_preview()
        for role, panel in self.panels.items():
            preview = capture.latest_preview(role) if capture else None
            brightness = None
            if preview and preview[1] > panel.shown_at:
                panel.shown_at = preview[1]
                image, brightness, ball = live_check(preview[0])
                if image is not None:
                    panel.image.show_pixmap(to_pixmap(image))
                    panel.brightness = (brightness, ball)
            panel.info.setText(self.status_text(details.get(role), panel.brightness,
                                                preview[1] if preview else None))

    @staticmethod
    def status_text(status, brightness, preview_at):
        if not status:
            return "<span style='color:#c33'>nicht verbunden</span>"
        warn = []
        fps = status.get("fps") or 0
        parts = [str(status.get("device", "")), f"{fps} fps (gemessen {float(status.get('measured_fps') or 0):.0f})",
                 f"{status.get('width', 0)}x{status.get('height', 0)} {status.get('format', '')}"]
        if fps and fps < 200:
            warn.append("keine 240 fps")
        exposure = float(status.get("exposure_us") or 0)
        if exposure > 0:
            parts.append(f"Verschluss 1/{1e6 / exposure:.0f} s · ISO {status.get('iso', '?')} · EV {status.get('exposure_ev', 0)}")
            if exposure > 1000:
                warn.append("Verschluss länger als 1/1000 s: mehr Licht")
        parts.append(f"Fokus {status.get('focus', '?')} ({status.get('af', '')})")
        parts.append(f"Puffer {float(status.get('buffer_s') or 0):.1f} s · {float(status.get('temp') or 0):.0f} °C · "
                     f"Schläger {status.get('club') or 'wie PC'} · offene Uploads {status.get('pending', 0)}")
        if brightness:
            parts.append(f"Live-Bild: Helligkeit {brightness[0]:.0f}/255, Ball {'erkannt' if brightness[1] else 'nicht erkannt'}")
            if brightness[0] < 40:
                warn.append("Bild sehr dunkel")
        if preview_at and time.time() - preview_at > 5:
            parts.append(f"Live-Bild {time.time() - preview_at:.0f} s alt")
        text = "<br>".join(parts)
        if warn:
            text += "<br><b style='color:#d60'>⚠ " + " · ".join(warn) + "</b>"
        return text

    # ------------------------------------------------------------------ Schlaege

    def reload_shots(self):
        selected = self.selected_folder()
        self.shot_list.clear()
        if not self.shots_root.is_dir():
            return
        folders = [f for f in self.shots_root.iterdir() if f.is_dir() and (f / "shot.json").is_file()]
        folders.sort(key=lambda f: (f / "shot.json").stat().st_mtime, reverse=True)
        for folder in folders[:80]:
            self.add_shot_item(folder)
        for i in range(self.shot_list.count()):
            if self.shot_list.item(i).data(Qt.UserRole) == selected:
                self.shot_list.setCurrentRow(i)

    def add_shot_item(self, folder, top=False):
        try:
            shot = json.loads((folder / "shot.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            shot = {}
        ref = shot.get("reference") or {}
        cams = [role for role in sorted(CAMERAS) if (folder / f"{role}.mp4").is_file()]
        when = datetime.fromtimestamp((folder / "shot.json").stat().st_mtime).strftime("%d.%m. %H:%M:%S")
        text = f"{when} · {folder.name.split('-')[0]} {folder.name[-6:]} · {shot.get('club') or '?'}"
        text += f"\n   R10 {ref['speed']} mph" if ref.get("speed") else "\n   ohne R10"
        text += " · " + (", ".join(cams) if cams else "kein Clip")
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, str(folder))
        if top:
            self.shot_list.insertItem(0, item)
        else:
            self.shot_list.addItem(item)
        return item

    def selected_folder(self):
        item = self.shot_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def show_selected(self, force=False):
        folder = self.selected_folder()
        if not folder:
            return
        role = next((r for r in sorted(CAMERAS) if os.path.isfile(os.path.join(folder, f"{r}.mp4"))), None)
        if role is None:
            self.show_result(folder, {"hinweis": "kein Clip vorhanden"}, None)
            return
        cached = Path(folder) / f"debug-{role}.json"
        if not force and cached.is_file() and cached.stat().st_mtime >= os.path.getmtime(os.path.join(folder, f"{role}.mp4")):
            try:
                self.show_result(folder, json.loads(cached.read_text(encoding="utf-8")), role)
                return
            except ValueError:
                pass
        self.start_analysis(folder, role)

    def clip_ready(self, folder, role):
        """Aus dem Upload-Thread: neuer Clip angekommen (weiter im GUI-Thread)."""
        self.clip_arrived.emit(str(folder), role)

    def on_clip_arrived(self, folder, role):
        if self.isVisible():
            self.start_analysis(folder, role, announce=True)

    def start_analysis(self, folder, role, announce=False):
        key = (folder, role)
        if key in self.running:
            return
        self.running.add(key)
        if announce:
            self.add_log(f"Neuer Clip {Path(folder).name[-8:]} ({role}) – wird ausgewertet …")
        else:
            self.sheet.source = None
            self.sheet.setText("Wird ausgewertet …")

        def run():
            started = time.time()
            try:
                result = analyze(folder, role, Path(folder) / f"debug-{role}.jpg")
                result["dauer_s"] = round(time.time() - started, 1)
                (Path(folder) / f"debug-{role}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                                                encoding="utf-8")
            except Exception as error:  # Auswertung darf den Connector nie stoppen
                logging.exception("Debugger-Auswertung fehlgeschlagen")
                result = {"hinweis": f"Auswertung fehlgeschlagen: {error}"}
            self.analysis_done.emit(folder, role, result)

        threading.Thread(target=run, daemon=True).start()

    def analysis_finished(self, folder, role, result):
        self.running.discard((folder, role))
        summary = ", ".join(f"{label} {result[key]}" for label, key in (
            ("Treffer", "treffer_s"), ("Streifen", "ballspur_d"), ("Winkel", "ballspur_winkel"),
            ("Auslöser +ms", "r10_latenz_ms"), ("⚠", "hinweis")) if result.get(key) not in (None, ""))
        self.add_log(f"Auswertung {Path(folder).name[-8:]} ({role}): {summary or 'keine Werte'}")
        ids = [self.shot_list.item(i).data(Qt.UserRole) for i in range(self.shot_list.count())]
        if folder not in ids:  # neuer Schlag: oben einfuegen und anzeigen
            self.add_shot_item(Path(folder), top=True)
            self.shot_list.blockSignals(True)
            self.shot_list.setCurrentRow(0)
            self.shot_list.blockSignals(False)
        if folder == self.selected_folder():
            self.show_result(folder, result, role)

    def show_result(self, folder, result, role):
        for row, (label, key) in enumerate(ROWS):
            value = "" if key is None else result.get(key, "")
            item = QTableWidgetItem(str(value))
            if key is None:
                item.setText({"Kamera": f"— Kamera {role or ''} —", "R10": "— Garmin R10 —"}[label])
            if key == "hinweis" and value:
                item.setForeground(QColor("#b80"))
            self.values.setItem(row, 0, item)
        sheet = Path(folder) / f"debug-{role}.jpg" if role else None
        if sheet and sheet.is_file():
            self.sheet.show_pixmap(QPixmap(str(sheet)))
        else:
            self.sheet.source = None
            self.sheet.setText(result.get("hinweis") or "kein Kontaktbogen")

    def open_folder(self):
        folder = self.selected_folder() or str(self.shots_root)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def add_log(self, text):
        self.log.appendPlainText(f"{datetime.now():%H:%M:%S}  {text}")
