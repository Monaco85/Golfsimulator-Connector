import logging
import socket
from threading import Event
from PySide6.QtCore import Signal
from src.settings import Settings
from src.worker_base import WorkerBase


class WorkerGSProStart(WorkerBase):
    gspro_started = Signal()


    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.name = 'WorkerGSProStart'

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
            try:
                socket.create_connection((self.settings.ip_address, int(self.settings.port)), 1).close()
                running = True
                self.gspro_started.emit()
            except Exception as e:
                if count >= 1800:  # Zeit, um im Startmenü einen Platz zu wählen
                    timeout = True
                    self.error.emit(e)
        self.finished.emit()
