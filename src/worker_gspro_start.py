import logging
import socket
from threading import Event
from PySide6.QtCore import Signal
from src.auto_click import clickButton
from src.ctype_screenshot import ScreenMirrorWindow
from src.settings import Settings
from src.simulators import GSPRO
from src.worker_base import WorkerBase


class WorkerGSProStart(WorkerBase):
    gspro_started = Signal()


    def __init__(self, settings: Settings, click_play=False):
        super().__init__()
        self.click_play = click_play  # nur wenn der Connector GSPro selbst gestartet hat
        self.settings = settings
        self.name = 'WorkerGSProStart'

    def __check(self):
        """Wirft einen Fehler, solange der Simulator noch nicht bereit ist."""
        window = self.settings.gspro_api_window_name
        if self.settings.simulator == GSPRO and self.settings.local_gspro() and window:
            # GSPro ist bereit, sobald sein API-Fenster offen ist
            ScreenMirrorWindow.find_window(window)
        else:
            socket.create_connection((self.settings.ip_address, int(self.settings.port)), 1).close()

    def run(self):
        self.started.emit()
        logging.debug(f'{self.name} Started')
        interval = 2 # check every 2 seconds
        timeout = False
        running = False
        count = 0
        logging.debug(f'{self.name} Warte auf den Simulator: {self.settings.ip_address}:{self.settings.port}')
        while not self._shutdown.is_set() and not running and not timeout:
            count = count + interval
            Event().wait(interval)
            if self.click_play and count <= 180:
                self.click_play = not clickButton(self.settings.gspro_config_window_name, self.settings.gspro_play_button_label)
            try:
                self.__check()
                running = True
                self.gspro_started.emit()
            except Exception:
                pass  # weiter warten, bis der Simulator seinen Anschluss geöffnet hat
        self.finished.emit()
