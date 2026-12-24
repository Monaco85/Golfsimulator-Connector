import logging
import os
import sys
from PySide6 import QtWidgets
from src import clubhouse_style
from src.MainWindow import MainWindow
from src.erststart import frage
from src.get_mutex import GetMutex
from src.golf_sensor import STUCK


def main():
    # Einstellungen und ball_tracking.exe liegen neben dem Programm, egal von wo es gestartet wird
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))

    mutex = GetMutex()
    if (app := mutex).IsRunning():
        print("Application is already running")
        sys.exit()

    app = QtWidgets.QApplication(sys.argv)
    clubhouse_style.apply(app)

    frage()
    window = MainWindow(app)
    window.show()

    app.exec()
    if STUCK:
        # Ein hängender Bluetooth-Thread lässt sich nicht beenden, und Qt würde beim Aufräumen abstürzen
        logging.shutdown()
        os._exit(0)