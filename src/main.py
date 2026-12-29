import logging
import os
import sys
from PySide6 import QtCore, QtWidgets
from src import clubhouse_style
from src.MainWindow import MainWindow
from src.erststart import frage
from src.get_mutex import GetMutex
from src.golf_sensor import STUCK
from src.graphics import allow_webgl
from src.updater import INSTALL, run_installer


def main():
    if len(sys.argv) == 4 and sys.argv[1] == INSTALL:
        app = QtWidgets.QApplication(sys.argv)
        clubhouse_style.apply(app)
        app.setWindowIcon(clubhouse_style.simulator_icon("clubhouse"))
        run_installer(sys.argv[2], sys.argv[3])
        return

    # Einstellungen und die config.ini der Putt-Kamera liegen neben dem Programm, egal von wo es gestartet wird
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))

    mutex = GetMutex()
    if (app := mutex).IsRunning():
        print("Application is already running")
        sys.exit()

    allow_webgl()
    # Muss vor der QApplication stehen, sonst lässt sich die Driving Range später nicht laden
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts)
    app = QtWidgets.QApplication(sys.argv)
    clubhouse_style.apply(app)
    app.setWindowIcon(clubhouse_style.simulator_icon("clubhouse"))

    frage()
    window = MainWindow(app)
    window.show()

    app.exec()
    if STUCK:
        # Ein hängender Bluetooth-Thread lässt sich nicht beenden, und Qt würde beim Aufräumen abstürzen
        logging.shutdown()
        os._exit(0)