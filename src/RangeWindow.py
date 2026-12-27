"""Driving Range: eigenes Fenster mit Ballflug und 3D-Schwung, auch ohne Simulator.

Die Ansicht selbst ist range/Schwung-3D.html, eine einzelne Datei ohne Netzzugriff. Hier werden nur Schläge und Rohdaten hineingereicht.
"""
import base64
import json
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.golf_sensor import CLUBS
from src.graphics import describe
from src.sensor_raw import FOLDER, OWN

# Im fertigen Programm neben der EXE, sonst im Quellcode-Ordner
PAGE = (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]) / \
    "range" / "Schwung-3D.html"
NAMES = {"DR": "Driver", "W3": "Holz 3", "W5": "Holz 5", "H3": "Hybrid 3", "H4": "Hybrid 4", "PW": "Pitching Wedge",
         "GW": "Gap Wedge", "SW": "Sand Wedge", "LW": "Lob Wedge", **{f"I{n}": f"Eisen {n}" for n in range(4, 10)}}
OLD_SHOTS, OLD_SWINGS = 30, 10  # so viele frühere Schläge und Rohdaten kommen beim Öffnen mit


def earlier(model, folder):
    """Letzte gemeinsame Schläge mit dem R10, die neuesten Rohdaten dazu."""
    shots = [{**{key: shot.get(key) for key in ("zeit", "schlaeger", "sensor", "r10")},
              "flug": model.correct(shot["sensor"], shot.get("schlaeger"), shot["id"])} for shot in model.shots[-OLD_SHOTS:]]
    folder, raw = Path(folder), []
    files = sorted((p for p in folder.iterdir() if OWN.fullmatch(p.name)), key=lambda p: p.name) if folder.is_dir() else []
    for path in files[-OLD_SWINGS:]:
        try:
            raw.append({"name": path.name, "text": path.read_text(encoding="ascii")})
        except (OSError, ValueError):
            logging.warning("Rohdaten nicht lesbar: %s", path.name)
    return shots, raw


class Page(QWebEnginePage):
    failed = Signal(str)

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.failed.emit(message)


class RangeWindow(QWidget):
    club_chosen = Signal(str)
    log = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Driving Range")
        self.resize(1400, 860)
        self.ready, self.waiting = False, []
        self.clubs = QComboBox()
        for club in CLUBS:
            self.clubs.addItem(NAMES[club], club)
        self.clubs.setCurrentIndex(self.clubs.findData("I7"))
        self.clubs.activated.connect(self._club_chosen)
        self.state = QLabel()
        self.full = QPushButton("Vollbild")
        self.full.setToolTip("Auch mit F11, zurück mit Esc")
        self.full.clicked.connect(self.toggle_full)
        self.view = QWebEngineView()
        self.view.setPage(Page(self.view))
        self.view.page().failed.connect(self._failed)
        self.view.page().setBackgroundColor(QColor("#101714"))
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        self.view.page().profile().downloadRequested.connect(self._download)
        self.view.loadFinished.connect(self._loaded)
        row = QHBoxLayout()
        row.setContentsMargins(12, 8, 12, 8)
        row.addWidget(QLabel("Schläger"))
        row.addSpacing(8)
        row.addWidget(self.clubs)
        row.addWidget(self.state, 1, Qt.AlignCenter)
        row.addWidget(self.full)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(row)
        layout.addWidget(self.view, 1)
        for key, action in (("F11", self.toggle_full), ("Esc", lambda: self.isFullScreen() and self.toggle_full())):
            QShortcut(QKeySequence(key), self, activated=action)
        self.show_state("", False)
        url = QUrl.fromLocalFile(str(PAGE))
        url.setQuery("range=1&leer=1&connector=1")
        self.view.load(url)

    def toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _failed(self, text):
        if "WebGL2" in text:
            cards = describe()
            text = f"Die 3D-Grafik startet auf diesem PC nicht. Grafikkarte: {cards}. Bitte den Grafiktreiber aktualisieren."
            self.view.page().runJavaScript(f"document.getElementById('ladetext').textContent = {json.dumps(text)}; 0")
        self.log.emit(f"Driving Range: {text}")

    def _loaded(self, ok):
        self.ready = ok
        if ok:
            for script in self.waiting:
                self.view.page().runJavaScript(script)
        else:
            self.log.emit(f"Die Driving Range ließ sich nicht laden: {PAGE}")
        self.waiting.clear()

    def call(self, name, *values):
        script = f"Schwung3D.{name}({', '.join(json.dumps(value) for value in values)})?.catch?.(e => console.error(e.message)); 0"
        if self.ready:
            self.view.page().runJavaScript(script)
        else:
            self.waiting.append(script)

    # ------------------------------------------------------------------ Schläge

    def shot(self, shot):
        self.call("schlag", shot)

    def r10(self, shot_id, values):
        self.call("r10", shot_id, values)

    def raw(self, shot_id, raw):
        details = raw.get("details") or {}
        meta = {"club": self.clubs.currentData()}
        if details:
            meta.update(kal={key: details[key] for key in ("schaft", "ziel", "oben")}, nullpunkt=details["nullpunkt"], treffer=details["treffer"])
        self.call("rohdaten", shot_id, {"kind": raw["kind"], "acc": raw["acc"], "gyro": raw["gyro"],
                                        "data": base64.b64encode(raw["data"]).decode("ascii")}, meta)

    def load_earlier(self, model, folder):
        shots, raw = earlier(model, Path(folder) / FOLDER)
        if shots:
            self.call("frueher", shots, raw)

    # ------------------------------------------------------------------ Leiste

    def show_state(self, text, ready):
        self.state.setText(text or "Kein Golfsensor verbunden. „Testschlag“ geht immer.")
        color = "#7FD49B" if ready else "#F0C062"
        self.state.setStyleSheet(f"font-size: 24px; font-weight: 600; color: {color}" if text else "")

    def show_club(self, club, fixed):
        """fixed: warum sich der Schläger hier nicht wählen lässt, sonst leer."""
        self.clubs.setEnabled(not fixed)
        self.clubs.setToolTip(fixed)
        index = self.clubs.findData(club)
        if index >= 0:
            self.clubs.setCurrentIndex(index)
        self.call("schlaeger", self.clubs.currentData())

    def _club_chosen(self, _):
        self.call("schlaeger", self.clubs.currentData())
        self.club_chosen.emit(self.clubs.currentData())

    def _download(self, download):
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        path, _ = QFileDialog.getSaveFileName(self, "Speichern", str(Path(folder) / download.downloadFileName()))
        if path:
            download.setDownloadDirectory(str(Path(path).parent))
            download.setDownloadFileName(Path(path).name)
            download.accept()
        else:
            download.cancel()
