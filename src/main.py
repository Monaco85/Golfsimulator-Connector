import os
import sys
from PySide6 import QtWidgets
from src import clubhouse_style
from src.MainWindow import MainWindow
from src.erststart import frage
from src.get_mutex import GetMutex
from src.updater import INSTALL, run_installer


def main():
    if len(sys.argv) == 4 and sys.argv[1] == INSTALL:
        app = QtWidgets.QApplication(sys.argv)
        clubhouse_style.apply(app)
        app.setWindowIcon(clubhouse_style.simulator_icon("clubhouse"))
        run_installer(sys.argv[2], sys.argv[3])
        return

    # Einstellungen und ball_tracking.exe liegen neben dem Programm, egal von wo es gestartet wird
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))

    mutex = GetMutex()
    if (app := mutex).IsRunning():
        print("Application is already running")
        sys.exit()

    app = QtWidgets.QApplication(sys.argv)
    clubhouse_style.apply(app)
    app.setWindowIcon(clubhouse_style.simulator_icon("clubhouse"))

    frage()
    window = MainWindow(app)
    window.show()

    app.exec()