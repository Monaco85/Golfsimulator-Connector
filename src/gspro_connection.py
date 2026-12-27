import logging
import os

from PySide6.QtCore import QThread, Signal, QObject
from PySide6.QtWidgets import QMessageBox
from src.ctype_screenshot import ScreenMirrorWindow
from src.gspro_connect import GSProConnect
from src.worker_gspro_messages import WorkerGSProMessages
from src.worker_gspro_start import WorkerGSProStart
from src.worker_gspro import WorkerGspro
from src.log_message import LogMessageSystems, LogMessageTypes
from src.worker_thread import WorkerThread
from src.simulators import GSPRO, SIMULATORS
from PySide6.QtCore import QProcess


class GSProConnection(QObject):

    connected_to_gspro = Signal()
    disconnected_from_gspro = Signal()
    club_selected = Signal(object)
    gspro_message = Signal(object)
    retry_connection = Signal()

    def __init__(self, main_window):
        super(GSProConnection, self).__init__()
        self.main_window = main_window
        self.current_club = None
        self.worker = None
        self.thread = None
        self.gspro_messages_thread = None
        self.gspro_messages_worker = None
        self.send_shot_thread = None
        self.send_shot_worker = None
        self.gspro_start_worker = None
        self.gspro_start_thread = None
        self.connected = False
        # Verbindung von selbst halten: beim Start und nach jedem Abbruch erneut verbinden, bis der Nutzer Disconnect klickt
        self.auto_reconnect = True
        self.click_play = False
        self.settings = main_window.settings
        self.gspro_connect = GSProConnect(
            self.settings.device_id,
            self.settings.units,
            self.settings.api_version
        )
        self.__gspro_disconnected()
        self.__setup_send_shot_thread()
        self.__setup_gspro_messages_thread()

    def __gspro_disconnected(self):
        self.main_window.gspro_connect_button.setEnabled(True)
        self.main_window.log_message(LogMessageTypes.ALL, LogMessageSystems.GSPRO_CONNECT, f'Disconnected from {self.settings.simulator_name}')
        self.main_window.gspro_connect_button.setText('Connect')
        self.main_window.gspro_status_label.setText('Not Connected')
        self.main_window.gspro_status_label.setStyleSheet(f"QLabel {{ background-color : red; color : white; }}")

    def __setup_send_shot_thread(self):
        self.send_shot_thread = QThread()
        self.send_shot_worker = WorkerGspro(self.gspro_connect)
        self.send_shot_worker.moveToThread(self.send_shot_thread)
        self.send_shot_worker.started.connect(self.__sending_shot)
        self.send_shot_worker.sent.connect(self.main_window.shot_sent)
        self.send_shot_worker.error.connect(self.__send_shot_error)
        self.send_shot_thread.started.connect(self.send_shot_worker.run)
        self.send_shot_thread.start()

    def __setup_gspro_messages_thread(self):
        self.gspro_messages_thread = QThread()
        self.gspro_messages_worker = WorkerGSProMessages(self.gspro_connect)
        self.gspro_messages_worker.moveToThread(self.gspro_messages_thread)
        self.gspro_messages_worker.club_selected.connect(self.__club_selected)
        self.gspro_messages_worker.error.connect(self.__gspro_messages_error)
        self.gspro_messages_worker.gspro_message.connect(self.__gspro_message)
        self.gspro_messages_thread.started.connect(self.gspro_messages_worker.run)
        self.gspro_messages_thread.start()

    def __gspro_message(self, message):
        self.gspro_message.emit(message)

    def __setup_connection_thread(self):
        self.thread = QThread()
        self.worker = WorkerThread(
            self.gspro_connect.init_socket, self.settings.ip_address, self.settings.port)
        self.worker.moveToThread(self.thread)
        self.worker.started.connect(self.__in_progress)
        self.worker.result.connect(self.__connected)
        self.worker.error.connect(self.__error)
        # self.worker.finished.connect(self.__finished)
        self.thread.started.connect(self.worker.run)
        self.retry_connection.connect(self.worker.run)
        self.thread.start()

    def __club_selecion_error(self, error):
        self.disconnect_from_gspro()
        msg = f"Error while trying to check for club selection messages from {self.settings.simulator_name}.\nMake sure {self.settings.simulator_name} is running, then press 'Connect'."
        self.__log_message(LogMessageTypes.LOGS, f'{msg}\nException: {format(error)}')
        QMessageBox.warning(self.main_window, f"{self.settings.simulator_name} Receive Error", msg)

    def __club_selected(self, club_data):
        logging.debug(f"{self.__class__.__name__} Club selected: {club_data['Player']['Club']}")
        if club_data['Player']['Club'] == "PT":
            self.main_window.club_selection.setText('Putter')
            self.main_window.club_selection.setStyleSheet(f"QLabel {{ background-color : green; color : white; }}")
        else:
            self.main_window.club_selection.setText(club_data['Player']['Club'])
            self.main_window.club_selection.setStyleSheet(f"QLabel {{ background-color : orange; color : white; }}")
        self.club_selected.emit(club_data)
        if self.current_club != club_data['Player']['Club']:
            self.main_window.log_message(LogMessageTypes.ALL, LogMessageSystems.CONNECTOR, f'Club selected: {club_data["Player"]["Club"]}')
            self.current_club = club_data['Player']['Club']

    def __send_shot_error(self, error):
        self.__log_message(LogMessageTypes.ALL, f'Schlag NICHT an {self.settings.simulator_name} gesendet: keine Verbindung')
        self.__log_message(LogMessageTypes.LOGS, f'Exception: {format(error)}')
        self.__connection_lost()

    def __gspro_messages_error(self, error):
        self.__log_message(LogMessageTypes.LOGS, f'Verbindung zu {self.settings.simulator_name} unterbrochen. Exception: {format(error)}')
        self.__connection_lost()

    def __connection_lost(self):
        self.disconnect_from_gspro()
        if self.auto_reconnect:
            self.wait_for_simulator()
        elif not self.main_window.range_open():  # auf der Driving Range spielt man auch ohne Simulator
            QMessageBox.warning(self.main_window, self.settings.simulator_name,
                                f"Keine Verbindung zu {self.settings.simulator_name}. Simulator starten und auf Connect klicken.")

    def wait_for_simulator(self):
        """Wartet im Hintergrund, bis der Simulator seinen Anschluss geöffnet hat, und verbindet dann."""
        if self.connected or (self.gspro_start_thread is not None and self.gspro_start_thread.isRunning()):
            return
        self.__shutdown_gspro_start_thread()
        self.__log_message(LogMessageTypes.ALL, f'Warte auf {self.settings.simulator_name} unter {self.settings.ip_address}:{self.settings.port} ...')
        self.main_window.gspro_status_label.setText('Warte auf Simulator')
        self.main_window.gspro_status_label.setStyleSheet("QLabel { background-color : orange; color : white; }")
        self.gspro_start_thread = QThread()
        self.gspro_start_worker = WorkerGSProStart(self.settings, self.click_play)
        self.click_play = False
        self.gspro_start_worker.moveToThread(self.gspro_start_thread)
        self.gspro_start_worker.error.connect(self.__gspro_start_error)
        self.gspro_start_thread.started.connect(self.gspro_start_worker.run)
        self.gspro_start_worker.gspro_started.connect(self.connect_to_gspro)
        self.gspro_start_worker.finished.connect(self.gspro_start_thread.quit)
        self.gspro_start_thread.start()

    def connect_to_gspro(self):
        self.auto_reconnect = True
        if self.connected or self.gspro_connect.connected():
            return
        self.main_window.gspro_connect_button.setEnabled(False)
        if self.thread is None:
            self.__setup_connection_thread()
        else:
            self.retry_connection.emit()
        self.__shutdown_gspro_start_thread()

    def disconnect_by_user(self):
        self.auto_reconnect = False
        self.__shutdown_gspro_start_thread()
        self.disconnect_from_gspro()

    def disconnect_from_gspro(self):
        if self.connected:
            self.connected = False
            self.__gspro_disconnected()
            self.send_shot_worker.stop()
            self.gspro_messages_worker.stop()
            self.gspro_connect.terminate_session()
            self.disconnected_from_gspro.emit()

    def __sending_shot(self):
        self.__log_message(LogMessageTypes.ALL, f'Sending shot to {self.settings.simulator_name}')

    def __in_progress(self):
        msg = 'Connecting...'
        self.__log_message(LogMessageTypes.ALL, f'Connecting to {self.settings.simulator_name}...')
        self.__log_message(LogMessageTypes.LOGS, f'Connection settings: {self.settings.to_json(True)}')
        self.main_window.gspro_status_label.setText(msg)
        self.main_window.gspro_status_label.setStyleSheet("QLabel { background-color : orange; color : white; }")
        self.main_window.gspro_connect_button.setEnabled(False)

    def __connected(self):
        if not self.gspro_connect.connected():  # inzwischen getrennt, z. B. durch einen Simulatorwechsel
            return
        self.connected = True
        self.main_window.gspro_connect_button.setEnabled(True)
        self.main_window.log_message(LogMessageTypes.ALL, LogMessageSystems.GSPRO_CONNECT, f'Connected to {self.settings.simulator_name}')
        self.main_window.gspro_connect_button.setText('Disconnect')
        self.main_window.gspro_status_label.setText('Connected')
        self.main_window.gspro_status_label.setStyleSheet(f"QLabel {{ background-color : green; color : white; }}")
        self.gspro_messages_worker.start()
        self.send_shot_worker.start()
        self.connected_to_gspro.emit()
        self.__warn_if_other_simulator_runs()

    def __error(self, error):
        self.disconnect_from_gspro()
        self.__gspro_disconnected()
        msg = f"Keine Verbindung zu {self.settings.simulator_name} unter {self.settings.ip_address}:{self.settings.port}."
        self.__log_message(LogMessageTypes.LOGS, f'{msg} Exception: {format(error)}')
        if self.auto_reconnect:
            self.wait_for_simulator()
        else:
            QMessageBox.warning(self.main_window, f"{self.settings.simulator_name} Connect Error",
                                msg + "\nSimulator starten, den Anschlussport prüfen und erneut auf Connect klicken.")

    @staticmethod
    def __runs(window):
        try:
            return bool(ScreenMirrorWindow.find_window(window))
        except Exception:
            return False

    def __warn_if_other_simulator_runs(self):
        """Beide Simulatoren nutzen denselben Port: Antwortet der andere, landen die Schläge dort."""
        if not self.settings.local_gspro() or self.__runs(self.settings.grspo_window_name):
            return
        for simulator, entry in SIMULATORS.items():
            if simulator != self.settings.simulator and self.__runs(entry["werte"]["grspo_window_name"]):
                self.__log_message(LogMessageTypes.ALL, f'Achtung: {self.settings.simulator_name} ist gewählt, aber {entry["name"]} '
                                                        f'läuft. Bitte {entry["name"]} beenden.')

    def simulator_changed(self):
        """Nach der Auswahl eines anderen Simulators: alte Verbindung lösen und auf den neuen warten."""
        self.__shutdown_gspro_start_thread()
        self.disconnect_from_gspro()
        if self.thread is not None:  # Adresse und Port stecken im alten Verbindungsthread
            self.retry_connection.disconnect(self.worker.run)
            self.thread.quit()
            self.thread.wait()
            self.thread = self.worker = None
        self.gspro_connect.terminate_session()
        self.current_club = None
        self.auto_reconnect = True
        self.wait_for_simulator()

    def shutdown(self):
        self.auto_reconnect = False
        self.__shutdown_gspro_start_thread()
        self.gspro_connect.terminate_session()
        self.connected = False
        self.__shutdown_threads()

    def __log_message(self, types, message):
        self.main_window.log_message(types, LogMessageSystems.GSPRO_CONNECT, message)

    def gspro_start(self, settings):
        """Startet den gewählten Simulator, falls er noch nicht läuft. Verbinden übernimmt wait_for_simulator."""
        if not (len(settings.gspro_path) > 0 and os.path.exists(settings.gspro_path)):
            self.__log_message(LogMessageTypes.ALL, f'{self.settings.simulator_name} nicht gestartet: Programmdatei nicht gefunden ({settings.gspro_path or "kein Pfad eingetragen"})')
            return
        gspro_running = False
        try:
            ScreenMirrorWindow.find_window(settings.grspo_window_name)
            gspro_running = True
        except Exception:
            pass
        if gspro_running:
            self.__log_message(LogMessageTypes.ALL, f'{self.settings.simulator_name} läuft schon')
            return
        try:
            self.main_window.log_message(LogMessageTypes.ALL, LogMessageSystems.CONNECTOR, f"Starte {self.settings.simulator_name}")
            logging.debug(f'Starting simulator: {settings.gspro_path}')
            QProcess.startDetached(settings.gspro_path, [], os.path.dirname(settings.gspro_path))
            self.click_play = settings.simulator == GSPRO
        except Exception as e:
            self.main_window.log_message(LogMessageTypes.LOGS, LogMessageSystems.CONNECTOR, f"Could not start {self.settings.simulator_name} at {settings.gspro_path}.\nException: {format(e)}")

    def __gspro_start_error(self, error):
        msg = f"Unable to automatically start {self.settings.simulator_name}."
        self.__log_message(LogMessageTypes.LOGS, f'{msg} Exception: {format(error)}')
        QMessageBox.warning(self.main_window, f"{self.settings.simulator_name} Start Error", msg)

    def __shutdown_threads(self):
        if self.gspro_messages_thread is not None:
            self.gspro_messages_worker.shutdown()
            self.gspro_messages_thread.quit()
            self.gspro_messages_thread.wait()
            self.gspro_messages_thread = None
            self.gspro_messages_worker = None
        if self.send_shot_thread is not None:
            self.send_shot_thread.quit()
            self.send_shot_thread.wait()
            self.send_shot_thread = None
            self.send_shot_worker = None
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait()
            self.thread = None
            self.worker = None

    def __shutdown_gspro_start_thread(self):
        logging.debug(f'{self.__class__.__name__} Shutting down threads, gspro_start_thread')
        if self.gspro_start_thread is not None:
            self.gspro_start_worker.shutdown()
            if self.gspro_start_thread.isRunning():
                logging.debug(f'{self.__class__.__name__} Quitting gspro_start_thread')
                self.gspro_start_thread.quit()
                self.gspro_start_thread.wait()
            self.gspro_start_thread = None
            self.gspro_start_worker = None
