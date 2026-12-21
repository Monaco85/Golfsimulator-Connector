"""Zeitlupen-Ansicht eines Clips mit Markierungen fuer Ball, Schlaegerkopf und Ballflug."""
import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from src.clubhouse_style import CREAM, FIELD, GOLD, SOFT
from src.shot_analysis import head_px, to_px

BALL_COLOR, FLIGHT_COLOR = "#6FC3FF", "#FF6B57"


class VideoView(QWidget):
    """Zeigt ein Bild. Klicks werden als Pixel im Originalvideo gemeldet."""
    clicked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 220)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.message = "Schlag in der Liste auswählen"
        self.jpegs, self.first, self.frame = [], 0, 0
        self.result, self.image = None, None
        self.gain, self.turns, self.near = 2.0, 0, True

    # ---------------------------------------------------------------- Inhalt

    def set_clip(self, jpegs, first):
        self.jpegs, self.first = jpegs, first

    def clear(self, message):
        self.jpegs, self.image, self.result, self.message = [], None, None, message
        self.update()

    def show_frame(self, frame):
        if not self.jpegs:
            return
        self.frame = min(max(frame, self.first), self.first + len(self.jpegs) - 1)
        self.image = cv2.imdecode(self.jpegs[self.frame - self.first], cv2.IMREAD_COLOR)
        self.update()

    def view_rect(self):
        """Sichtbarer Bereich im Originalbild."""
        h, w = self.image.shape[:2]
        ball = (self.result or {}).get("ball")
        if not self.near or not ball:
            return QRectF(0, 0, w, h)
        aspect = self.width() / max(1, self.height())
        if self.turns % 2:
            aspect = 1 / aspect
        height = min(h, 20 * ball[2] / max(1.0, min(aspect, 1.6)) ** 0.5)
        width = min(w, height * aspect)
        left = min(max(0.0, ball[0] - width / 2), w - width)
        top = min(max(0.0, ball[1] - height / 2), h - height)
        return QRectF(left, top, width, height)

    def geometry_now(self):
        """(sichtbarer Bereich, Massstab, gedrehte Breite, gedrehte Hoehe)."""
        view = self.view_rect()
        w, h = (view.height(), view.width()) if self.turns % 2 else (view.width(), view.height())
        return view, min(self.width() / w, self.height() / h), w, h

    def to_widget(self, x, y):
        view, scale, _, _ = self.geometry_now()
        dx, dy = x - view.center().x(), y - view.center().y()
        for _ in range(self.turns):
            dx, dy = -dy, dx
        return QPointF(self.width() / 2 + dx * scale, self.height() / 2 + dy * scale)

    def to_video(self, position):
        view, scale, _, _ = self.geometry_now()
        dx, dy = (position.x() - self.width() / 2) / scale, (position.y() - self.height() / 2) / scale
        for _ in range(self.turns):
            dx, dy = dy, -dx
        return view.center().x() + dx, view.center().y() + dy

    # ---------------------------------------------------------------- Zeichnen

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(FIELD))
        if self.image is None:
            painter.setPen(QColor(SOFT))
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        view, scale, _, _ = self.geometry_now()
        x0, y0 = int(view.left()), int(view.top())
        part = self.image[y0:int(view.bottom()) + 1, x0:int(view.right()) + 1]
        part = cv2.cvtColor(cv2.convertScaleAbs(part, alpha=self.gain), cv2.COLOR_BGR2RGB)
        part = np.ascontiguousarray(part)
        shown = QImage(part.data, part.shape[1], part.shape[0], part.shape[1] * 3, QImage.Format_RGB888)
        painter.save()
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(90 * self.turns)
        painter.scale(scale, scale)
        painter.drawImage(QPointF(x0 - view.center().x(), y0 - view.center().y()), shown)
        painter.restore()
        self.draw_marks(painter, scale)

    def draw_marks(self, painter, scale):
        result = self.result or {}
        ball = result.get("ball")
        if not ball:
            return
        diam = ball[2]
        self.ring(painter, ball[:2], diam * 0.62 * scale, BALL_COLOR, 1.5)
        if result.get("treffer_bild") is None:
            return
        offset = self.frame - result["treffer_bild"]
        path = [(int(k), head_px(result, int(k))) for k in sorted(result["kopf"], key=int)]
        if path:
            painter.setPen(QPen(QColor(244, 209, 140, 110), 1.5, Qt.DashLine))
            points = [self.to_widget(*p) for _, p in path]
            for a, b in zip(points, points[1:]):
                painter.drawLine(a, b)
            for (k, _), point in zip(path, points):
                if k != offset:
                    painter.setBrush(QColor(244, 209, 140, 120))
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(point, 3, 3)
        if point := head_px(result, offset):
            head = result["kopf"][str(offset)]
            self.ring(painter, point, max(7, diam * 0.5 * scale), GOLD, 2.5 if head["quelle"] == "hand" else 1.8,
                      Qt.SolidLine if head["quelle"] != "vorschlag" else Qt.DashLine)
        flight = (result.get("ballflug") or {}).get("punkte", {})
        if str(self.frame) in flight:
            self.ring(painter, to_px(flight[str(self.frame)], ball[:2], diam), diam * 0.62 * scale, FLIGHT_COLOR, 2)
        painter.setPen(QColor(CREAM))

    def ring(self, painter, point, radius, color, width, style=Qt.SolidLine):
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(color), width, style))
        center = self.to_widget(*point)
        painter.drawEllipse(center, radius, radius)
        painter.drawPoint(center)

    # ---------------------------------------------------------------- Maus

    def mousePressEvent(self, event):
        if self.image is None or event.button() != Qt.LeftButton:
            return
        x, y = self.to_video(event.position())
        h, w = self.image.shape[:2]
        if 0 <= x < w and 0 <= y < h:
            self.clicked.emit(x, y)
