"""Erster Start: Einstellungen des bisherigen MLM2PRO-GSPro-Connectors übernehmen (R10, Putt-Kamera, Kalibrierung).
Es wird nur kopiert, der alte Ordner bleibt unverändert."""
import os
import shutil

from PySide6.QtWidgets import QFileDialog, QMessageBox

# config.ini und error.png gehören zu ball_tracking.exe (Putt-Kamera)
DATEIEN = ['config.ini', 'ball_tracking.exe', 'error.png']


def uebernehme(alt: str, neu: str) -> list:
    """Kopiert die Einstellungen von alt nach neu und gibt die Namen der kopierten Dateien zurück."""
    kopiert = []
    if os.path.abspath(alt) == os.path.abspath(neu):
        return kopiert
    quelle = os.path.join(alt, 'appdata')
    if not os.path.isfile(os.path.join(quelle, 'settings.json')):
        return kopiert
    ziel = os.path.join(neu, 'appdata')
    os.makedirs(ziel, exist_ok=True)
    for name in os.listdir(quelle):
        if name.endswith('.json') and os.path.isfile(os.path.join(quelle, name)):
            shutil.copy2(os.path.join(quelle, name), ziel)
            kopiert.append(name)
    for name in DATEIEN:
        if os.path.isfile(os.path.join(alt, name)):
            shutil.copy2(os.path.join(alt, name), neu)
            kopiert.append(name)
    return kopiert


def frage():
    neu = os.getcwd()
    if os.path.isfile(os.path.join(neu, 'appdata', 'settings.json')):
        return
    antwort = QMessageBox.question(
        None, 'Erster Start',
        'Einstellungen aus deinem bisherigen GSPro-Connector übernehmen?\n\n'
        'Wähle dazu gleich den Ordner, in dem MLM2Pro-GSPro-Connector.exe liegt. '
        'Dort wird nichts verändert.')
    while antwort == QMessageBox.StandardButton.Yes:
        ordner = QFileDialog.getExistingDirectory(None, 'Ordner des bisherigen Connectors')
        if not ordner:
            return
        kopiert = uebernehme(ordner, neu)
        if kopiert:
            QMessageBox.information(None, 'Erster Start', 'Übernommen: ' + ', '.join(kopiert))
            return
        antwort = QMessageBox.question(
            None, 'Erster Start', 'In diesem Ordner liegen keine Connector-Einstellungen.\nAnderen Ordner wählen?')
