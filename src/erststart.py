"""Erster Start: Einstellungen und Handyschläge eines bisherigen Connectors übernehmen (R10, Putt-Kamera, Kalibrierung).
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
    quellen = [os.path.join(alt, 'appdata'), alt, os.path.join(alt, 'appdata', 'appdata')]
    quelle = next((q for q in quellen if os.path.isfile(os.path.join(q, 'settings.json'))), None)
    if quelle is None:
        return kopiert
    ziel = os.path.join(neu, 'appdata')
    os.makedirs(ziel, exist_ok=True)
    for name in os.listdir(quelle):
        if name.endswith('.json') and os.path.isfile(os.path.join(quelle, name)):
            shutil.copy2(os.path.join(quelle, name), ziel)
            kopiert.append(name)
    schlaege = os.path.join(quelle, 'phone-shots')
    if os.path.isdir(schlaege):
        shutil.copytree(schlaege, os.path.join(ziel, 'phone-shots'), dirs_exist_ok=True)
        kopiert.append('Handyschläge')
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
        'Einstellungen und Handyschläge aus deinem bisherigen Connector übernehmen?\n\n'
        'Wähle dazu gleich den Ordner, in dem die bisherige Connector-EXE liegt. '
        'Dort wird nichts verändert. Viele Videos brauchen einen Moment.')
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
