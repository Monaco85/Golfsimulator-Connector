"""Aussehen von The Clubhouse fuer den Connector: Tannengruen, Gold und das GB-Wappen.

Die Farben entsprechen Oberflaeche.cs im Simulator.
"""
import base64
import re
import tempfile
from pathlib import Path

from PySide6.QtCore import QDir, QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

GOLD, DARK, BASE, LIGHT = "#F4D18C", "#091A16", "#132B25", "#2B5240"
SOFT, PANEL, BAR, EDGE = "#B8CFC4", "#061411", "#0E201B", "#406B59"
FIELD, OFF, CREAM = "#050F0D", "#3D544D", "#FFF9E9"
GOOD, WARN, BAD, INFO = "#2F7D54", "#A9752A", "#8C3A30", "#2C5E73"
STATUS = {"red": BAD, "green": GOOD, "orange": WARN, "blue": INFO, "white": "transparent"}

CSS = f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; }}
QWidget {{ background: {PANEL}; color: {CREAM}; }}
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
QToolTip {{ background: {BAR}; color: {CREAM}; border: 1px solid {EDGE}; padding: 4px; }}
QGroupBox {{ background: {BAR}; border: 1px solid #1B3A31; border-radius: 12px; margin-top: 0; padding: 34px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: border; left: 14px; top: 9px; color: {GOLD}; background: transparent; }}
QGroupBox QWidget {{ background: transparent; }}
QPushButton, QToolButton {{ background: #193830; color: {CREAM}; border: 1px solid {EDGE}; border-radius: 9px;
    padding: 6px 10px; font-weight: 600; }}
QPushButton:hover, QToolButton:hover {{ background: #2B5745; border-color: {GOLD}; }}
QPushButton:pressed, QPushButton:checked, QToolButton:pressed, QPushButton[wichtig="true"] {{
    background: {GOLD}; border-color: {GOLD}; color: {DARK}; }}
QPushButton[wichtig="true"]:hover {{ background: #FFE3A8; }}
QPushButton:disabled {{ background: {BASE}; color: #6F877D; border-color: #24443A; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{ background: {FIELD}; color: {CREAM};
    border: 1px solid {EDGE}; border-radius: 8px; padding: 4px 8px; selection-background-color: {GOLD};
    selection-color: {DARK}; }}
QGroupBox QLineEdit, QGroupBox QTextEdit, QGroupBox QPlainTextEdit, QGroupBox QComboBox {{ background: {FIELD}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QComboBox:hover {{ border-color: {GOLD}; }}
QComboBox::drop-down {{ border: 0; width: 24px; }}
QComboBox::down-arrow {{ image: url(clubhouse:pfeil.png); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {BAR}; color: {CREAM}; border: 1px solid {EDGE};
    selection-background-color: {GOLD}; selection-color: {DARK}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {EDGE}; border-radius: 5px; background: {FIELD}; }}
QCheckBox::indicator:hover {{ border-color: {GOLD}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; image: url(clubhouse:haken.png); }}
QTabWidget::pane {{ border: 0; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: {BASE}; color: {CREAM}; border-radius: 9px; padding: 9px 22px; margin: 4px 8px 8px 0;
    font-weight: 600; }}
QTabBar::tab:hover {{ background: {LIGHT}; }}
QTabBar::tab:selected {{ background: {GOLD}; color: {DARK}; }}
QTableWidget {{ background: {BAR}; alternate-background-color: #11261F; gridline-color: #1B3A31;
    border: 1px solid #1B3A31; border-radius: 10px; selection-background-color: {LIGHT}; selection-color: {CREAM}; }}
QTableWidget::item {{ padding: 0 6px; }}
QHeaderView {{ background: {BAR}; }}
QHeaderView::section {{ background: {BASE}; color: {SOFT}; border: 0; border-right: 1px solid #1B3A31; padding: 5px 8px;
    font-weight: 600; }}
QTableCornerButton::section {{ background: {BASE}; border: 0; }}
QScrollArea {{ border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle {{ background: {EDGE}; border-radius: 5px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {GOLD}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent;
    width: 0; height: 0; }}
QSlider::groove:horizontal {{ height: 6px; background: {OFF}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {GOLD}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {CREAM}; width: 16px; margin: -6px 0; border-radius: 8px; }}
QSplitter::handle {{ background: transparent; }}
QToolBar {{ background: {PANEL}; border: 0; spacing: 6px; padding: 8px 12px 0 12px; }}
QStatusBar {{ background: {PANEL}; color: {SOFT}; }}
QProgressBar {{ background: {FIELD}; border: 1px solid {EDGE}; border-radius: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {GOOD}; border-radius: 7px; }}
"""

# Das GB-Wappen gehört Golf Bitches und steht nicht unter der GPL, siehe HINWEISE.md
CREST = (
    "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"
    "p9wAAAAASUVORK5CYII="
)


def crest(height=44):
    pixmap = QPixmap()
    pixmap.loadFromData(base64.b64decode(CREST))
    return pixmap.scaledToHeight(height, Qt.SmoothTransformation)


def simulator_icon(simulator):
    """The Clubhouse bekommt das GB-Wappen, GSPro ein neutrales Golfsymbol, denn sein Logo ist eine fremde Marke."""
    if simulator != "clubhouse":
        return tinted(QIcon(":/ico/ico/Iconsmind-Outline-Golf-2.ico"), GOLD)
    logo, square = crest(54), QPixmap(64, 64)
    square.fill(Qt.transparent)
    painter = QPainter(square)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(DARK))  # dunkler Grund, sonst verschwindet das Gold auf der goldenen Markierung
    painter.drawRoundedRect(0, 0, 64, 64, 12, 12)
    painter.drawPixmap((64 - logo.width()) // 2, 5, logo)
    painter.end()
    return QIcon(square)


def draw_symbols():
    """Pfeil und Haken fuer das Stylesheet als kleine Dateien ablegen, Qt nimmt dort nur Dateien an."""
    folder = Path(tempfile.gettempdir()) / "clubhouse-connector"
    folder.mkdir(exist_ok=True)
    for name, color, points in (("pfeil", GOLD, ((5, 9), (12, 16), (19, 9))), ("haken", DARK, ((5, 12), (10, 17), (19, 7)))):
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(color), 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline([QPointF(*point) for point in points])
        painter.end()
        pixmap.save(str(folder / f"{name}.png"))
    QDir.setSearchPaths("clubhouse", [str(folder)])


def apply(app):
    draw_symbols()
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in ((QPalette.Window, PANEL), (QPalette.WindowText, CREAM), (QPalette.Base, BAR),
                        (QPalette.AlternateBase, BASE), (QPalette.Text, CREAM), (QPalette.Button, BASE),
                        (QPalette.ButtonText, CREAM), (QPalette.Highlight, GOLD), (QPalette.HighlightedText, DARK),
                        (QPalette.PlaceholderText, "#7E988D"), (QPalette.Link, GOLD)):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(CSS)


def status_css(css):
    """Uebersetzt die Signalfarben der Statusfelder (rot, gruen, orange ...) in die Clubhouse-Farben."""
    match = re.search(r"background-color\s*:\s*(\w+)", css)
    color = STATUS.get(match[1], match[1]) if match else "transparent"
    text = "transparent" if color == "transparent" else CREAM
    return (f"QLabel {{ background-color: {color}; color: {text}; border-radius: 8px; padding: 4px 8px;"
            " font-size: 10pt; font-weight: 600; }")


def tame(label):
    """Statusfeld umfaerben: Alle spaeteren setStyleSheet-Aufrufe laufen durch die Uebersetzung, leere Felder verschwinden."""
    kind = type(label)
    label.setStyleSheet = lambda css: kind.setStyleSheet(label, status_css(css))
    label.setStyleSheet(label.styleSheet())

    def set_text(text):
        kind.setText(label, text)
        label.setVisible(bool(text))

    label.setText = set_text
    set_text(label.text())


def tinted(icon, color=CREAM):
    """Schwarzes Symbol in heller Farbe fuer die dunkle Oberflaeche."""
    pixmap = icon.pixmap(48, 48)
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    return QIcon(pixmap)


def update_icon(color=CREAM):
    """Pfeil nach unten in eine Ablage."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPolyline([QPointF(24, 6), QPointF(24, 30)])
    painter.drawPolyline([QPointF(14, 21), QPointF(24, 31), QPointF(34, 21)])
    painter.drawPolyline([QPointF(7, 31), QPointF(7, 41), QPointF(41, 41), QPointF(41, 31)])
    painter.end()
    return QIcon(pixmap)


def range_icon(color=CREAM):
    """Fahne auf dem Grün."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPolyline([QPointF(20, 38), QPointF(20, 7), QPointF(37, 14), QPointF(20, 21)])
    painter.drawArc(6, 34, 36, 9, 0, 360 * 16)
    painter.end()
    return QIcon(pixmap)


def header(toolbar, first_action):
    """Kopfleiste: Wappen und Titel links, Symbole rechts."""
    for action in toolbar.actions():
        if not action.isSeparator():
            action.setIcon(tinted(action.icon()))
    logo = QLabel()
    logo.setPixmap(crest(46))
    title = QLabel(f"<span style='font-size:17pt; font-weight:700; color:{GOLD}'>The Clubconnector</span><br>"
                   f"<span style='color:{SOFT}'>Connector und Schlaglabor</span>")
    title.setContentsMargins(8, 0, 0, 0)
    space = QWidget()
    space.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    for widget in (logo, title, space):
        toolbar.insertWidget(first_action, widget)
    toolbar.setMovable(False)
