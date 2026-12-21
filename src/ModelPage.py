"""Modell-Seite: Wie gut trifft die Handyerkennung die Werte des Garmin R10?"""
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from src.club_tracking import MIN_SHOTS
from src.clubhouse_style import CREAM, EDGE, GOLD, SOFT
from src.phone_capture import CAMERAS
from src.shot_model import MIN_TRAIN, TARGETS

COLORS = {"brauchbar": "#7FD49B", "Tendenz": "#F0C062"}


class Scatter(QWidget):
    """R10-Wert gegen Vorhersage. Auf der Linie stimmen beide ueberein."""
    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 320)
        self.title, self.unit, self.points = "", "", []

    def show_points(self, title, unit, points):
        self.title, self.unit, self.points = title, unit, points
        self.update()

    def area(self):
        side = min(self.width() - 84, self.height() - 74)
        return QRectF((self.width() - side) / 2 + 20, 20, side, side)

    def scale(self):
        values = [v for _, a, b in self.points for v in (a, b)]
        low, high = min(values), max(values)
        margin = max((high - low) * 0.08, 0.5)
        return low - margin, high + margin

    def position(self, r10, predicted):
        area, (low, high) = self.area(), self.scale()
        return QPointF(area.left() + (r10 - low) / (high - low) * area.width(),
                       area.bottom() - (predicted - low) / (high - low) * area.height())

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.points:
            painter.setPen(QColor(SOFT))
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap,
                             f"Noch kein Vergleich.\nDazu braucht es mindestens {MIN_TRAIN} R10-Schläge mit erkanntem Schlägerkopf.")
            return
        area, (low, high) = self.area(), self.scale()
        painter.setPen(QPen(QColor(EDGE), 1))
        painter.drawRoundedRect(area, 6, 6)
        painter.setPen(QPen(QColor(SOFT), 1.2, Qt.DashLine))
        painter.drawLine(area.bottomLeft(), area.topRight())
        painter.setPen(QColor(SOFT))
        for part in (0.1, 0.5, 0.9):
            value = low + part * (high - low)
            text = f"{value:.0f}" if high - low > 8 else f"{value:.1f}"
            painter.drawText(QRectF(area.left() + part * area.width() - 40, area.bottom() + 4, 80, 18), Qt.AlignCenter, text)
            painter.drawText(QRectF(area.left() - 68, area.bottom() - part * area.height() - 9, 60, 18),
                             Qt.AlignRight | Qt.AlignVCenter, text)
        painter.drawText(QRectF(area.left(), area.bottom() + 24, area.width(), 20), Qt.AlignCenter,
                         f"R10: {self.title} ({self.unit})")
        painter.save()
        painter.translate(area.left() - 72, area.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-120, -10, 240, 20), Qt.AlignCenter, "Modell")
        painter.restore()
        painter.setPen(QPen(QColor("#061411"), 1))
        painter.setBrush(QColor(GOLD))
        for _, r10, predicted in self.points:
            painter.drawEllipse(self.position(r10, predicted), 5, 5)

    def mousePressEvent(self, event):
        if self.points:
            def distance(point):
                gap = self.position(point[1], point[2]) - event.position()
                return gap.x() ** 2 + gap.y() ** 2
            nearest = min(self.points, key=distance)
            if distance(nearest) < 200:
                self.chosen.emit(nearest[0])


class ModelPage(QWidget):
    show_shot = Signal(str)

    def __init__(self, shots_page, export):
        super().__init__()
        self.page = shots_page
        self.camera = QComboBox()
        self.camera.addItems(sorted(CAMERAS))
        self.camera.currentIndexChanged.connect(self.refresh)
        train = QPushButton("Neu lernen")
        train.setProperty("wichtig", True)
        train.clicked.connect(shots_page.train)
        export_button = QPushButton("Trainingsdaten exportieren")
        export_button.clicked.connect(export)
        self.export_button = export_button
        self.state = QLabel(wordWrap=True)
        self.state.setStyleSheet(f"color: {SOFT}")
        shots_page.training_text.connect(self.state.setText)
        shots_page.model_changed.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("Kamera"))
        top.addWidget(self.camera)
        top.addWidget(train)
        top.addWidget(export_button)
        top.addWidget(self.state, 1)

        left = QGroupBox("Genauigkeit an unbekannten Schlägen")
        left_layout = QVBoxLayout(left)
        self.table = QTableWidget(len(TARGETS), 5)
        self.table.setHorizontalHeaderLabels(["Wert", "Schläge", "Modell daneben", "Durchschnitt daneben", "Urteil"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self.show_target)
        left_layout.addWidget(self.table, 1)
        text = QLabel(
            "Geprüft wird jeder Schlag mit einem Modell, das ihn nicht kennt. „Durchschnitt daneben“ ist der Fehler, "
            "wenn man immer den Mittelwert rät. Erst wenn das Modell deutlich darunter liegt, hat es etwas gelernt."
            "<br><br><b>So wird es besser</b><br>"
            f"1. Bei mindestens {MIN_SHOTS} Schlägen den Schlägerkopf setzen, dann „Neu lernen“.<br>"
            "2. Weitere Schläge ansehen: Stimmt die Erkennung, bestätigen, sonst korrigieren.<br>"
            "3. Mit dem R10 viele verschiedene Schläge aufnehmen, langsam bis voll. Ab etwa 30 Schlägen wird das "
            "Urteil belastbar.<br>"
            "4. Kamera stehen lassen. Nach einem Umbau die alten Schläge vom Lernen ausschließen.", wordWrap=True)
        text.setStyleSheet(f"color: {SOFT}")
        left_layout.addWidget(text)

        right = QGroupBox("Modell gegen R10")
        right_layout = QVBoxLayout(right)
        self.scatter = Scatter()
        self.scatter.setToolTip("Klick auf einen Punkt öffnet den Schlag")
        self.scatter.chosen.connect(self.show_shot)
        right_layout.addWidget(self.scatter)
        body = QHBoxLayout()
        body.addWidget(left, 3)
        body.addWidget(right, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addLayout(top)
        layout.addLayout(body, 1)
        self.refresh()
        self.table.selectRow(0)

    def refresh(self):
        info = self.page.model.info(self.camera.currentText())
        learned = self.page.model.data.get("gelernt_am")
        if not info:
            self.state.setText("Für diese Kamera wurde noch nichts gelernt.")
        else:
            count = info["gelernt_aus"]
            head = f"Schlägerkopf-Erkennung aus {count} geprüften Schlägen gelernt" if info.get("detektor") else \
                f"Schlägerkopf-Erkennung noch nicht gelernt ({count} von {MIN_SHOTS} nötigen Schlägen geprüft)"
            when = datetime.fromisoformat(learned).strftime("%d.%m.%Y %H:%M") if learned else "?"
            self.state.setText(f"Stand {when}. {head}.")
        for row, (key, (name, unit, _)) in enumerate(TARGETS.items()):
            goal = info.get("ziele", {}).get(key, {})
            digits = 0 if unit == "rpm" else 1
            known = "fehler" in goal
            verdict = goal.get("urteil", "noch nicht gelernt")
            for column, value in enumerate((
                    f"{name}", str(goal.get("anzahl", 0)), f"± {goal['fehler']:.{digits}f} {unit}" if known else "–",
                    f"± {goal['fehler_durchschnitt']:.{digits}f} {unit}" if known else "–", verdict)):
                item = QTableWidgetItem(value)
                item.setForeground(QColor(COLORS.get(verdict, SOFT) if column == 4 else CREAM))
                if column in (1, 2, 3):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, column, item)
        self.show_target()

    def show_target(self):
        row = max(0, self.table.currentRow())
        key = list(TARGETS)[row]
        name, unit, _ = TARGETS[key]
        goal = self.page.model.info(self.camera.currentText()).get("ziele", {}).get(key, {})
        self.scatter.show_points(name, unit, goal.get("pruefung", []))
