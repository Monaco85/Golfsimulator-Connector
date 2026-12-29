"""Webcam-Putten (cam-putting-py von alleexx) als eigener Prozess des Connectors."""
import os
import sys
from threading import Thread

ARGUMENT = "--putt-kamera"
SOURCE = "https://github.com/alleexx/cam-putting-py"


def command(params):
    """Befehl, der die Putt-Kamera aus diesem Programm startet."""
    start = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(sys.argv[0])]
    return start + [ARGUMENT, str(os.getpid())] + params


def _exit_with(pid):
    """Die Putt-Kamera darf den Connector nicht überleben, sonst sperrt sie beim Update die Programmdateien."""
    import win32api
    import win32con
    import win32event
    try:
        connector = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except win32api.error:
        os._exit(0)
    win32event.WaitForSingleObject(connector, win32event.INFINITE)
    os._exit(0)


def run(arguments):
    """arguments: Prozessnummer des Connectors, danach die Parameter von ball_tracking."""
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))
    Thread(target=_exit_with, args=(int(arguments[0]),), daemon=True).start()
    sys.argv = [sys.argv[0]] + arguments[1:]
    from src.webcam_putting import ball_tracking  # läuft beim Import, bis das Fenster mit q geschlossen wird
