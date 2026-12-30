import logging
import os
from dataclasses import dataclass
from datetime import datetime
from threading import Thread
from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QShowEvent
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QTableWidgetItem, QTextEdit, QVBoxLayout)
from src.SettingsForm import SettingsForm
from src.MainWindow_ui import Ui_MainWindow
from src.appdata import AppDataPaths
from src.ball_data import BallData, BallMetrics
from src.ball_flight import MAX_PERCENT
from src.device_launch_monitor_bluetooth_mlm2pro import DeviceLaunchMonitorBluetoothMLM2PRO
from src.device_launch_monitor_bluetooth_r10 import DeviceLaunchMonitorBluetoothR10
from src.device_launch_monitor_relay_server import DeviceLaunchMonitorRelayServer
from src.devices import Devices
from src.log_message import LogMessage, LogMessageSystems, LogMessageTypes
from src.phone_capture import BALL_TYPES, PhoneCapture
from src import camera_shot, clubhouse_style
from src.ModelPage import ModelPage
from src.SensorPage import SensorPage, to_ball_data
from src.ShotsPage import ShotsPage
from src.shot_analysis import read_json
from src.shot_model import effective_shot
from src.putting_settings import PuttingSettings
from src.settings import Settings, LaunchMonitor
from src.simulators import SIMULATORS
from src.PuttingForm import PuttingForm
from src.gspro_connection import GSProConnection
from src.device_launch_monitor_screenshot import DeviceLaunchMonitorScreenshot
from src.putting import Putting
from src.updater import Updater, current_build, program_folder
from src.training_export import club_code, export_training_data


@dataclass
class LogTableCols:
    date = 0
    system = 1
    message = 2


class MainWindow(QMainWindow, Ui_MainWindow):
    training_export_finished = Signal(object, object)
    r10_simulator_shot = Signal(object)
    camera_simulator_shot = Signal(object)
    phone_log = Signal(str)
    version = '1.0 (auf Basis von V1.04.51)'
    app_name = 'The Clubconnector'
    homepage = 'https://github.com/Monaco85/Golfsimulator-Connector'
    clubhouse_page = 'https://theclubhouse.monaco85.de'
    good_shot_color = clubhouse_style.GOOD
    good_putt_color = '#7A6A24'
    bad_shot_color = clubhouse_style.BAD
    corrected_value_color = clubhouse_style.WARN

    def __init__(self, app):
        super().__init__()
        self.setupUi(self)
        self.launch_monitor = None
        self.edit_fields = {}
        self.app = app
        self.app_paths = AppDataPaths('mlm2pro-gspro-connect')
        self.app_paths.setup()
        self.__setup_logging()
        self.settings = Settings(self.app_paths)
        self.phone_capture = None
        self.camera_shots_sent = set()
        self.direction_clip = None  # Schlag, dessen Clip die Richtung zum wartenden Sensorschlag liefert
        self.__setup_pages()
        self.training_export_finished.connect(self.__training_export_finished)
        self.phone_timer = QTimer(self)
        self.phone_timer.timeout.connect(self.__update_phone_status)
        self.phone_timer.start(1000)
        self.__setup_phone_capture()
        self.gspro_connection = GSProConnection(self)
        self.gspro_connection.gspro_connect.length_percent = self.settings.length_percent
        self.r10_simulator_shot.connect(self.gspro_connection.send_shot_worker.run)
        self.camera_simulator_shot.connect(self.gspro_connection.send_shot_worker.run)
        self.shots_page.clip_measured.connect(self.forward_camera_shot)
        self.phone_log.connect(lambda text: self.log_message(LogMessageTypes.LOGS, "Handy", text))
        self.shots_page.log.connect(self.phone_log)
        self.sensor_page.log.connect(lambda text: self.log_message(LogMessageTypes.LOGS, "Golfsensor", text))
        self.sensor_page.camera_wanted = self.__camera_wanted
        self.sensor_page.simulator_shot.connect(self.gspro_connection.send_shot_worker.run)
        self.gspro_connection.club_selected.connect(self.sensor_page.club_selected)
        for signal in (self.gspro_connection.club_selected, self.gspro_connection.connected_to_gspro,
                       self.gspro_connection.disconnected_from_gspro):
            signal.connect(self.__range_club)
        self.settings_form = SettingsForm(settings=self.settings, app_paths=self.app_paths)
        self.putting_settings = PuttingSettings(self.app_paths)
        self.putting_settings_form = PuttingForm(main_window=self)
        self.putting = Putting(main_window=self)
        self.setWindowTitle(f"{MainWindow.app_name} {MainWindow.version}")
        self.__setup_ui()
        self.__auto_start()

    def __setup_logging(self):
        settings = Settings(self.app_paths)
        level = logging.DEBUG
        path = self.app_paths.get_log_file_path(name=None, create=True, history=settings.keep_log_history == 'Yes')
        if os.path.isfile(path):
            os.unlink(path)
        logging.basicConfig(
            format="%(asctime)s,%(msecs)-3d %(levelname)-8s [%(filename)s:%(lineno)d] %(message)s",
            datefmt="%Y-%m-%d:%H:%M:%S",
            level=level,
            filename=path,
            encoding='utf-8',
            force=True
        )
        logging.getLogger(__name__)
        logging.getLogger("PIL.PngImagePlugin").setLevel(logging.CRITICAL + 1)
        logging.debug(f"App Version: {MainWindow.version}")
        path = os.getcwd()
        for file in os.listdir(path):
            if file.endswith(".traineddata"):
                dt = datetime.fromtimestamp(os.stat(file).st_ctime)
                size = os.stat(file).st_size
                logging.debug(f"Training file name: {file} Date: {dt} Size: {size}")

    def showEvent(self, event: QShowEvent) -> None:
        super(QMainWindow, self).showEvent(event)

    def __setup_ui(self):
        self.__setup_launch_monitor()
        self.actionAbout.triggered.connect(self.__about)
        self.actionSettings.triggered.connect(self.__settings)
        self.gspro_connect_button.clicked.connect(self.__gspro_connect)
        self.main_tab.setCurrentIndex(0)
        #self.log_table.horizontalHeader().setStretchLastSection(True)
        self.log_table.setHorizontalHeaderLabels(['Zeit', 'Quelle', 'Meldung'])
        self.log_table.setColumnWidth(LogTableCols.date, 160)
        self.log_table.setColumnWidth(LogTableCols.message, 1000)
        self.log_table.resizeRowsToContents()
        self.log_table.setTextElideMode(Qt.ElideNone)
        headings = ['Result']
        vla = list(BallData.properties).index(BallMetrics.VLA)+1
        hla = list(BallData.properties).index(BallMetrics.HLA)+1
        for metric in BallData.properties:
            headings.append(BallData.properties[metric])
        self.shot_history_table.resizeRowsToContents()
        self.shot_history_table.setTextElideMode(Qt.ElideNone)
        self.shot_history_table.setColumnCount(len(BallData.properties)+1)
        self.shot_history_table.setHorizontalHeaderLabels(headings)
        self.shot_history_table.setColumnWidth(vla, 150)
        self.shot_history_table.setColumnWidth(hla, 150)
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        self.shot_history_table.horizontalHeader().setFont(font)
        self.shot_history_table.selectionModel().selectionChanged.connect(self.__shot_history_changed)
        self.restart_button.clicked.connect(self.__restart_connector)
        self.pause_button.clicked.connect(self.__pause_connector)
        self.restart_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.settings_form.saved.connect(self.__settings_saved)
        # Find and load refs to all edit fields
        self.__find_edit_fields()

    def __auto_start(self):
        # Der Connector startet den gewählten Simulator und verbindet sich gleich beim Programmstart, ohne auf einen Platz zu warten
        if self.settings.auto_start_all_apps == 'Yes':
            self.gspro_connection.gspro_start(self.settings)
        self.gspro_connection.wait_for_simulator()
        if self.settings.auto_start_all_apps == 'Yes':
            if self.settings.device_id != LaunchMonitor.RELAY_SERVER and \
                    self.settings.device_id != LaunchMonitor.MLM2PRO_BT and \
                    self.settings.device_id != LaunchMonitor.R10_BT and \
                    hasattr(self.settings, 'default_device') and self.settings.default_device != 'None':
                self.log_message(LogMessageTypes.LOG_WINDOW, LogMessageSystems.CONNECTOR, f'Default Device specified, attempting to auto start all software')
                devices = Devices(self.app_paths)
                device = devices.find_device(self.settings.default_device)
                if not device is None:
                    self.launch_monitor.select_device.select_device(device)
                    self.log_message(LogMessageTypes.LOG_WINDOW, LogMessageSystems.CONNECTOR, f'Selecting Device:{device.name}')
            elif self.settings.device_id == LaunchMonitor.MLM2PRO_BT or \
                    self.settings.device_id == LaunchMonitor.R10_BT:
                self.launch_monitor.server_start_stop()
            elif self.settings.device_id == LaunchMonitor.RELAY_SERVER:
                self.launch_monitor.resume()
            self.putting.putting_stop_start()

    def __settings_saved(self):
        # Reload updated settings
        self.settings.load()
        self.__setup_launch_monitor()
        self.__setup_phone_capture()

    def __setup_pages(self):
        """Hauptseite, Modell-Seite und Kopfleiste im Clubhouse-Stil aus den vorhandenen Bedienelementen zusammensetzen."""
        self.r10_box = QGroupBox("Launch Monitor")
        QVBoxLayout(self.r10_box).addWidget(self.server_control_widget)
        self.groupBox.setTitle("Simulator")
        self.simulator_choice = QComboBox()
        self.simulator_choice.setIconSize(QSize(24, 24))
        self.simulator_choice.setToolTip("Lädt die passenden Einstellungen. Es darf nur einer der beiden Simulatoren laufen.")
        for simulator, entry in SIMULATORS.items():
            self.simulator_choice.addItem(clubhouse_style.simulator_icon(simulator), entry["name"], simulator)
        self.simulator_choice.setCurrentIndex(self.simulator_choice.findData(self.settings.simulator))
        self.simulator_choice.activated.connect(lambda _: self.__simulator_chosen(self.simulator_choice.currentData()))
        self.verticalLayout.insertWidget(0, self.simulator_choice)
        self.length_choice = QComboBox()
        for percent in range(MAX_PERCENT, -MAX_PERCENT - 1, -1):
            self.length_choice.addItem(f"Länge {percent:+d} %" if percent else "Länge wie gemessen", percent)
        self.length_choice.setCurrentIndex(self.length_choice.findData(self.settings.length_percent))
        self.length_choice.activated.connect(lambda _: self.__length_chosen(self.length_choice.currentData()))
        self.verticalLayout.insertWidget(1, self.length_choice)
        shots = os.path.join(self.app_paths.app_data_path, "phone-shots")
        self.shots_page = ShotsPage(lambda: self.phone_capture, shots, self.settings,
                                    (self.__setup_phone_group(), self.r10_box, self.groupBox))
        self.model_page = ModelPage(self.shots_page, self.__export_training_data)
        self.model_page.show_shot.connect(self.__show_shot)
        self.main_tab.insertTab(0, self.shots_page, "Schläge")
        self.main_tab.insertTab(1, self.model_page, "Modell")
        self.sensor_page = SensorPage(self.settings, os.path.join(self.app_paths.app_data_path, "sensor-schlaege.json"))
        self.main_tab.insertTab(2, self.sensor_page, "Sensor")
        self.range_window = None
        self.sensor_page.range_wanted.connect(self.open_range)
        self.main_tab.setTabText(self.main_tab.indexOf(self.connector_tab), "Simulator")
        self.main_tab.setTabText(self.main_tab.indexOf(self.log_tab), "Protokoll")
        for label in (self.gspro_status_label, self.club_selection, self.putting_system_label,
                      self.putting_server_status_label, self.selected_device, self.selected_mirror_app,
                      self.connector_status, self.ocr_training_file_label, self.mode_label, self.server_status_label,
                      self.server_connection_label, self.launch_monitor_rssi_label, self.launch_monitor_battery_label,
                      self.launch_monitor_event_label, self.token_expiry_label):
            clubhouse_style.tame(label)
        for table in (self.shot_history_table, self.log_table):
            table.verticalHeader().hide()
        clubhouse_style.header(self.toolBar, self.actionDevices)
        # Erst nach header(), das alle vorhandenen Symbole einfärbt
        self.actionWebsite = QAction(clubhouse_style.simulator_icon("clubhouse"), "Webseite", self)
        self.actionWebsite.setToolTip("Webseite von The Clubhouse öffnen")
        self.actionWebsite.triggered.connect(lambda: QDesktopServices.openUrl(QUrl(MainWindow.clubhouse_page)))
        self.toolBar.insertAction(self.actionAbout, self.actionWebsite)
        self.actionRange = QAction(clubhouse_style.range_icon(), "Driving Range", self)
        self.actionRange.setToolTip("Driving Range öffnen: Ballflug und Schwung in 3D, auch ohne Simulator")
        self.actionRange.triggered.connect(self.open_range)
        self.toolBar.insertAction(self.actionWebsite, self.actionRange)
        self.actionUpdate = QAction(clubhouse_style.update_icon(), "Update", self)
        self.actionUpdate.setToolTip("Nach Updates suchen")
        self.toolBar.insertAction(self.actionAbout, self.actionUpdate)
        self.updater = Updater(self, self.actionUpdate)
        self.resize(1480, 940)

    def open_range(self):
        if self.range_window is None:
            try:
                # Erst hier laden: Der eingebaute Browser braucht Zeit und Speicher
                from src.RangeWindow import PAGE, RangeWindow
                if not PAGE.is_file():
                    raise OSError(f"Die Datei fehlt: {PAGE}")
                window = RangeWindow()
            except (ImportError, OSError) as error:
                logging.exception("Driving Range nicht verfügbar")
                QMessageBox.warning(self, "Driving Range", f"Die Driving Range ließ sich nicht öffnen.\n\n{error}")
                return
            page, self.range_window = self.sensor_page, window
            window.setWindowIcon(self.windowIcon())
            window.log.connect(lambda text: self.log_message(LogMessageTypes.LOGS, LogMessageSystems.CONNECTOR, text))
            window.club_chosen.connect(self.__range_club_chosen)
            page.range_shot.connect(window.shot)
            page.range_r10.connect(window.r10)
            page.range_raw.connect(window.raw)
            page.state_changed.connect(window.show_state)
            page.range_club_changed.connect(self.__range_club)
            window.show_state(*page.state())
            window.load_earlier(page.model, self.app_paths.app_data_path)
            self.__range_club()
            if page.range_club()[0] is None:
                self.__range_club_chosen(window.clubs.currentData())
        window = self.range_window
        window.showNormal() if window.isMinimized() else window.show()
        window.raise_()
        window.activateWindow()

    def range_open(self):
        return self.range_window is not None and self.range_window.isVisible()

    def __range_club(self, *_):
        """Ohne Simulator wählt man den Schläger auf der Range, sonst folgt sie dem Simulator."""
        if self.range_window:
            club, mounted = self.sensor_page.range_club()
            self.range_window.show_club(club, "Der Schläger ist auf der Seite „Sensor“ fest eingestellt." if mounted else
                                        "Den Schläger bestimmt der Simulator." if self.gspro_connection.connected else "")

    def __range_club_chosen(self, club):
        if not self.gspro_connection.connected:
            player = (self.sensor_page.club_data or {}).get("Player") or {}
            handed = player.get("Handed") or ("LH" if self.sensor_page.left() else "RH")
            self.sensor_page.club_selected({"Player": {"Handed": handed, "Club": club}})

    def __show_shot(self, shot_id):
        self.main_tab.setCurrentWidget(self.shots_page)
        self.shots_page.select_shot(os.path.join(str(self.shots_page.root), shot_id), self.model_page.camera.currentText())

    def __setup_phone_group(self):
        """Handyeinstellungen fuer die Hauptseite; Änderungen gelten und speichern sofort."""
        group = QGroupBox("Handy")
        form = QFormLayout(group)
        self.phone_enabled = QCheckBox("Handyverbindung im WLAN erlauben")
        self.phone_enabled.setChecked(self.settings.phone_capture_enabled)
        self.phone_ball_type = QComboBox()
        for value, label in BALL_TYPES.items():
            self.phone_ball_type.addItem(label, value)
        self.phone_ball_type.setCurrentIndex(max(0, self.phone_ball_type.findData(self.settings.phone_ball_type)))
        self.phone_trigger = QComboBox()
        self.phone_trigger.addItem("Garmin R10", "r10")
        self.phone_trigger.addItem("Handykamera", "camera")
        self.phone_trigger.setCurrentIndex(max(0, self.phone_trigger.findData(self.settings.phone_trigger_source)))
        self.phone_camera_play = QCheckBox("Kamerawerte an den Simulator senden")
        self.phone_camera_play.setChecked(self.settings.phone_camera_play)
        self.phone_camera_play.setToolTip(
            "Nur mit Auslöser „Handykamera“. Gesendet wird, was das Modell als brauchbar einstuft.")
        self.phone_play_status = QLabel()
        self.phone_play_status.setWordWrap(True)
        self.phone_training_club = QLineEdit(self.settings.phone_training_club)
        self.phone_training_club.setPlaceholderText("z. B. I7 · leer = Simulator")
        self.phone_code = QLineEdit(self.settings.phone_capture_code, readOnly=True)
        self.phone_status = QLabel()
        self.phone_status.setWordWrap(True)
        form.addRow(self.phone_enabled)
        form.addRow("Balltyp", self.phone_ball_type)
        form.addRow("Aufnahmeauslöser", self.phone_trigger)
        form.addRow(self.phone_camera_play)
        form.addRow(self.phone_play_status)
        form.addRow("Trainingsschläger", self.phone_training_club)
        form.addRow("Verbindungscode", self.phone_code)
        form.addRow(self.phone_status)
        self.phone_enabled.toggled.connect(self.__phone_settings_changed)
        self.phone_ball_type.currentIndexChanged.connect(self.__phone_settings_changed)
        self.phone_trigger.currentIndexChanged.connect(self.__phone_settings_changed)
        self.phone_camera_play.toggled.connect(self.__phone_settings_changed)
        self.phone_training_club.editingFinished.connect(self.__phone_settings_changed)
        return group

    def __phone_settings_changed(self, *_):
        text = self.phone_training_club.text().strip()
        club = club_code(text) if text else ''
        if text and not club:
            QMessageBox.warning(self, "Trainingsschläger", "Bitte ein Kürzel wie I7, PW oder DR eingeben.")
            self.phone_training_club.setText(self.settings.phone_training_club)
            return
        self.phone_training_club.setText(club)
        self.settings.phone_capture_enabled = self.phone_enabled.isChecked()
        self.settings.phone_ball_type = self.phone_ball_type.currentData()
        self.settings.phone_trigger_source = self.phone_trigger.currentData()
        self.settings.phone_camera_play = self.phone_camera_play.isChecked()
        self.settings.phone_training_club = club
        self.settings.save()
        self.__setup_phone_capture()

    def __setup_phone_capture(self):
        if not self.settings.phone_capture_enabled and self.phone_capture:
            self.phone_capture.close()
            self.phone_capture = None
        elif self.settings.phone_capture_enabled and not self.phone_capture:
            try:
                self.phone_capture = PhoneCapture(
                    os.path.join(self.app_paths.app_data_path, 'phone-shots'),
                    self.settings.phone_capture_code, self.settings.phone_ball_type,
                    notify=self.phone_log.emit, clip_ready=self.__clip_ready,
                )
            except OSError as error:
                logging.error("Handyverbindung konnte nicht gestartet werden: %s", error)
        if self.phone_capture:
            if (self.phone_capture.trigger_source != self.settings.phone_trigger_source
                    or self.phone_capture.ball_type != self.settings.phone_ball_type):
                with self.phone_capture.lock:
                    self.phone_capture.camera_shots.clear()
            self.phone_capture.ball_type = self.settings.phone_ball_type
            self.phone_capture.trigger_source = self.settings.phone_trigger_source
            self.phone_capture.training_club = club_code(self.settings.phone_training_club)
        self.__update_phone_status()

    def __clip_ready(self, folder, role):
        # laeuft im Upload-Thread; die Seite reicht es per Signal in den GUI-Thread weiter
        self.shots_page.clip_ready(folder, role)

    def __export_training_data(self):
        destination = QFileDialog.getExistingDirectory(self, "Zielordner für Trainingsdaten auswählen")
        if not destination:
            return
        self.model_page.export_button.setEnabled(False)
        self.model_page.export_button.setText("Export läuft …")
        source = os.path.join(self.app_paths.app_data_path, "phone-shots")

        def run_export():
            try:
                result = export_training_data(source, destination)
            except Exception as error:
                logging.exception("Export der Trainingsdaten fehlgeschlagen")
                self.training_export_finished.emit(None, str(error))
            else:
                self.training_export_finished.emit(result, None)

        Thread(target=run_export, name="training-export").start()

    @Slot(object, object)
    def __training_export_finished(self, result, error):
        self.model_page.export_button.setEnabled(True)
        self.model_page.export_button.setText("Trainingsdaten exportieren")
        if error:
            QMessageBox.warning(self, "Trainingsdaten", error)
            return
        folder, summary = result
        counts = ", ".join(f"{club}: {count}" for club, count in summary["shots_by_club"].items())
        misshits = sum(summary["misshits_by_club"].values())
        QMessageBox.information(self, "Trainingsdaten",
                                f"{folder}\n\nSchläge pro Schläger: {counts or 'keine'}\n"
                                f"Davon Misshits: {misshits}\n"
                                f"Zur Prüfung: {summary['review_count']}")

    def __camera_plays(self):
        return (self.phone_capture is not None and self.settings.phone_camera_play
                and self.phone_capture.trigger_source == "camera")

    def __simulator_club(self):
        connection = getattr(self, "gspro_connection", None)
        return connection.current_club if connection else None

    def __update_camera_play(self):
        """Schalter nur im Kameramodus; darunter steht, was dem Modell für den aktuellen Schläger noch fehlt."""
        self.phone_camera_play.setEnabled(self.settings.phone_trigger_source == "camera")
        self.phone_play_status.setVisible(self.__camera_plays())
        if not self.__camera_plays():
            return
        club = self.phone_capture.current_club() or club_code(self.__simulator_club())
        lines = []
        for cam in sorted(status.get("role") for status in self.phone_capture.phone_details()):
            lacking = camera_shot.missing(self.shots_page.model.info(cam).get("ziele", {}), club)
            lines.append(f"Kamera {cam}, {club or 'kein Schläger'}: " + (
                "bereit zum Spielen" if not lacking else f"noch nicht brauchbar: {', '.join(lacking)}"))
        self.phone_play_status.setText("\n".join(lines) or "Kein Handy verbunden")

    @Slot(str, str, object)
    def __direction_cameras(self, club):
        """Kameras, die für diesen Schläger Richtung und Schlagfläche sicher genug messen."""
        ready = [status.get("role") for status in self.phone_capture.phone_details()] if self.phone_capture else []
        return [cam for cam in ready if camera_shot.direction_usable(self.shots_page.model.info(cam).get("ziele", {}), club)]

    def __camera_wanted(self, club):
        """Der Sensor hat einen Schlag: Liefert gleich eine Kamera die Richtung dazu?

        Bei Luftbällen kommt immer ein Clip, denn der R10 misst sie nicht und löst deshalb nie aus.
        """
        self.direction_clip = None
        if self.phone_capture is None:
            return False
        direction = (self.sensor_page.plays() and self.settings.sensor_camera and bool(self.__direction_cameras(club)))
        foam = self.phone_capture.ball_type == "foam"
        if not direction and not foam:
            return False
        if self.phone_capture.trigger_source == "camera" and not foam:  # das Handy hat schon selbst ausgelöst
            return True
        try:
            self.direction_clip = self.phone_capture.trigger_sensor(club)
        except (OSError, ValueError):
            logging.exception("Clip zum Sensorschlag konnte nicht angefordert werden")
        return direction and self.direction_clip is not None

    def __sensor_direction(self, folder, cam, result):
        """Gehört der Clip zu einem Sensorschlag, der auf seine Richtung wartet? Dann fliegt der Ball jetzt."""
        held, name = self.sensor_page.held, os.path.basename(folder)
        if held is None or cam not in self.__direction_cameras(held["club"]):
            return False
        if self.phone_capture.trigger_source == "camera" and name != self.direction_clip:
            if self.direction_clip or not name.startswith("camera-") or camera_shot.too_late(
                    read_json(os.path.join(folder, "shot.json"), {}), read_json(os.path.join(folder, f"{cam}.json"), {})):
                return False
        elif name != self.direction_clip:
            return False
        shot = {**effective_shot(folder), "schlaeger": held["club"]}
        guess = self.shots_page.model.predict(shot, result) if result and not result.get("fehler") else {}
        values = camera_shot.with_direction(held["values"], held["sensor"], guess)
        self.sensor_page.camera_done(values, "die Kamera hat den Ball nicht erkannt")
        return True

    def forward_camera_shot(self, folder, cam, result):
        """Neuer, ausgewerteter Clip: im Kameramodus als Schlag an den Simulator, sonst nichts."""
        name = os.path.basename(folder)
        if self.__sensor_direction(folder, cam, result):
            return
        if not self.__camera_plays() or not name.startswith("camera-") or name in self.camera_shots_sent:
            return
        shot, simulator_club = effective_shot(folder), self.__simulator_club()
        shot["schlaeger"] = shot["schlaeger"] or club_code(simulator_club)
        goals = self.shots_page.model.info(cam).get("ziele", {})
        guess = self.shots_page.model.predict(shot, result) if result and not result.get("fehler") else {}
        values = None
        if self.sensor_page.plays():
            reason = "der Golfsensor spielt"
        elif simulator_club == "PT":
            reason = "Putter gewählt, die Putt-Kamera zählt"
        else:
            reason = camera_shot.too_late(read_json(os.path.join(folder, "shot.json"), {}),
                                          read_json(os.path.join(folder, f"{cam}.json"), {}))
            if reason is None:
                values, reason = camera_shot.simulator_values(guess, goals, shot["schlaeger"])
        if values is None:
            self.phone_log.emit(f"Kameraschlag {name[-8:]} nicht an den Simulator gesendet: {reason}")
            return
        self.camera_shots_sent.add(name)
        self.phone_log.emit("Kameraschlag {} an den Simulator: {}, Ball {:.0f} mph, Abflug {:.1f}°, Richtung {:.1f}°, "
                            "Spin {:.0f}".format(name[-8:], shot["schlaeger"], *(values[key] for key in camera_shot.FLIGHT)))
        self.camera_simulator_shot.emit(to_ball_data(values, shot["schlaeger"]))

    def __update_phone_status(self):
        self.__update_camera_play()
        if not self.phone_capture:
            self.phone_status.setText("Handy: Ports 9300/8090 prüfen" if self.settings.phone_capture_enabled else "")
            return
        phones, ready, last_clip = self.phone_capture.status()
        ball = BALL_TYPES[self.settings.phone_ball_type]
        text = f"Handy: {ball} · {phones} verbunden · {ready} aufnahmebereit"
        club = self.phone_capture.current_club()
        if club:
            text += f" · Schläger {club}"
        if last_clip:
            text += f" · Clip: {last_clip}"
        self.phone_status.setText(text)

    @Slot(object, dict)
    def capture_r10_shot(self, ball_data, raw_metrics):
        if not ball_data.good_shot or ball_data.speed <= 0:
            self.log_message(LogMessageTypes.LOGS, LogMessageSystems.BLUETOOTH,
                             "R10: Schlag erkannt, aber nicht lesbar (Ballgeschwindigkeit 0). Nichts gespeichert.")
            return
        self.log_message(
            LogMessageTypes.LOGS, LogMessageSystems.BLUETOOTH,
            "R10: Ball {:.1f} mph, VLA {:.1f}°, HLA {:.1f}°, Spin {:.0f}, Schläger {:.1f} mph".format(
                *(float(getattr(ball_data, key, 0) or 0) for key in ("speed", "vla", "hla", "total_spin", "club_speed"))))
        self.sensor_page.r10_shot(ball_data)
        if self.phone_capture:
            try:
                self.phone_capture.trigger_r10(ball_data, raw_metrics)
            except (OSError, ValueError):
                logging.exception("R10-Referenz konnte nicht gespeichert werden")

    @Slot(object)
    def forward_r10_shot(self, ball_data):
        if self.sensor_page.plays():
            self.log_message(LogMessageTypes.LOGS, LogMessageSystems.BLUETOOTH,
                             "R10-Werte gehen nicht an den Simulator, der Golfsensor spielt")
        elif self.phone_capture is None or self.phone_capture.trigger_source != "camera":
            self.r10_simulator_shot.emit(ball_data)
        else:
            self.log_message(LogMessageTypes.LOGS, LogMessageSystems.BLUETOOTH,
                             "R10-Werte gehen im Modus „Handykamera“ nicht an den Simulator")

    def __setup_launch_monitor(self):
        if self.settings_form.prev_device_id != self.settings.device_id:
            if self.launch_monitor is not None:
                self.launch_monitor.shutdown()
            if self.settings.device_id != LaunchMonitor.RELAY_SERVER and \
                    self.settings.device_id != LaunchMonitor.MLM2PRO_BT and \
                    self.settings.device_id != LaunchMonitor.R10_BT:
                self.launch_monitor = DeviceLaunchMonitorScreenshot(self)
                self.device_control_widget.show()
                self.server_control_widget.hide()
                self.actionDevices.setEnabled(True)
                self.launch_monitor.update_mevo_mode()
            else:
                self.device_control_widget.hide()
                self.server_control_widget.show()
                if self.settings.device_id == LaunchMonitor.RELAY_SERVER:
                    self.launch_monitor = DeviceLaunchMonitorRelayServer(self)
                elif self.settings.device_id == LaunchMonitor.MLM2PRO_BT:
                    self.launch_monitor = DeviceLaunchMonitorBluetoothMLM2PRO(self)
                else:
                    self.launch_monitor = DeviceLaunchMonitorBluetoothR10(self)
                self.actionDevices.setEnabled(False)
            self.launch_monitor_groupbox.setTitle("Letzter Schlag")
            self.r10_box.setTitle(self.settings.device_id)
            relay = self.settings.device_id == LaunchMonitor.RELAY_SERVER  # reicht Schläge unverändert durch
            self.length_choice.setEnabled(not relay)
            self.length_choice.setToolTip(
                "Beim Relay Server nicht möglich, er reicht die Schläge unverändert weiter." if relay else
                "So viel weiter oder kürzer fliegen volle Schläge im Simulator als gemessen. Putts, Schlagliste und "
                "Lernen bleiben bei den gemessenen Werten.")
            self.r10_box.setVisible(not self.server_control_widget.isHidden())

    def __restart_connector(self):
        self.launch_monitor.resume()

    def shot_sent(self, balldata):
        self.__add_shot_history_row(balldata)

    def __pause_connector(self):
        self.launch_monitor.pause()

    def closeEvent(self, event: QShowEvent) -> None:
        self.phone_timer.stop()
        self.updater.shutdown()
        self.shots_page.shutdown()
        self.sensor_page.close_sensor()
        if self.range_window:
            # Sonst liefe das Programm mit dem zweiten Fenster weiter
            self.range_window.close()
            self.range_window.deleteLater()
            self.range_window = None
        if self.phone_capture:
            self.phone_capture.close()
            self.phone_capture = None
        logging.debug(f'{MainWindow.app_name} Closing gspro connection')
        self.gspro_connection.shutdown()
        logging.debug(f'{MainWindow.app_name} Closing putting')
        self.putting.shutdown()
        logging.debug(f'{MainWindow.app_name} Closing launch monitor connection')
        self.launch_monitor.shutdown()

    def __settings(self):
        self.settings_form.show()

    def __simulator_chosen(self, simulator):
        if simulator == self.settings.simulator:
            return
        self.settings.select_simulator(simulator)
        self.log_message(LogMessageTypes.ALL, LogMessageSystems.CONNECTOR, f"Simulator gewählt: {self.settings.simulator_name}")
        self.gspro_connection.simulator_changed()

    def __length_chosen(self, percent):
        self.settings.length_percent = percent
        self.settings.save()
        self.gspro_connection.gspro_connect.length_percent = percent
        self.log_message(LogMessageTypes.ALL, LogMessageSystems.CONNECTOR,
                         f"Länge im Simulator: {percent:+d} %" if percent else "Länge im Simulator: wie gemessen")

    def __gspro_connect(self):
        if self.gspro_connection.connected:
            self.gspro_connection.disconnect_by_user()
        else:
            self.gspro_connection.connect_to_gspro()

    def __about(self):
        build = current_build(program_folder() or "")
        QMessageBox.information(self, "About", f"{MainWindow.app_name}\nVersion: {MainWindow.version}"
                                f"{f', Build {build}' if build else ''}\n\n"
                                "Freies Programm unter der GPL-3.0, ohne jede Gewährleistung. Umgebaut aus dem MLM2PRO-GSPro-Connector von "
                                "springbok. Inoffiziell: nicht von springbok, GSPro oder Garmin.\n\n"
                                "Name und GB-Wappen gehören Golf Bitches, siehe HINWEISE.md.\n\n"
                                f"The Clubhouse: {MainWindow.clubhouse_page}\nQuellcode: {MainWindow.homepage}")

    def log_message(self, message_types, message_system, message):
        self.__add_log_row(
            LogMessage(
                message_types=message_types,
                message_system=message_system,
                message=message
            )
        )

    def __add_log_row(self, message: LogMessage):
        if message.display_on(LogMessageTypes.LOG_WINDOW):
            row = self.log_table.rowCount()
            self.log_table.insertRow(row)
            item = QTableWidgetItem(datetime.now().strftime("%Y/%m/%d %H:%M:%S"))
            item.setFlags(item.flags() ^ Qt.ItemIsEditable)
            self.log_table.setItem(row, LogTableCols.date, item)
            item = QTableWidgetItem(message.message_system)
            item.setFlags(item.flags() ^ Qt.ItemIsEditable)
            self.log_table.setItem(row, LogTableCols.system, item)
            item = QTableWidgetItem(message.message)
            item.setFlags(item.flags() ^ Qt.ItemIsEditable)
            self.log_table.setItem(row, LogTableCols.message, item)
            self.log_table.selectRow(self.log_table.rowCount()-1)
        if message.display_on(LogMessageTypes.LOG_FILE):
            logging.log(logging.INFO, message.message_string())
        if message.display_on(LogMessageTypes.STATUS_BAR):
            self.statusbar.showMessage(message.message, 2000)

    def __add_shot_history_row(self, balldata: BallData):
        row = self.shot_history_table.rowCount()
        self.shot_history_table.insertRow(row)
        i=1
        for metric in BallData.properties:
            error = False
            correction = False
            if len(balldata.errors) > 0 and metric in balldata.errors and len(balldata.errors[metric]):
                error = True
                value = 'Error'
            elif len(balldata.corrections) > 0 and metric in balldata.corrections and len(balldata.corrections[metric]):
                correction = True
                value = str(getattr(balldata, metric))
            else:
                value = str(getattr(balldata, metric))
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignHCenter|Qt.AlignVCenter)
            item.setFlags(item.flags() ^ Qt.ItemIsEditable)
            self.shot_history_table.setItem(row, i, item)
            if error:
                item.setBackground(QColor(MainWindow.bad_shot_color))
            elif correction:
                item.setBackground(QColor(MainWindow.corrected_value_color))
            else:
                if balldata.putt_type is None:
                    item.setBackground(QColor(MainWindow.good_shot_color))
                else:
                    item.setBackground(QColor(MainWindow.good_putt_color))
            i = i + 1
        result = 'Success'
        if not balldata.good_shot:
            result = 'Failure'
            for metric in balldata.errors:
                self.log_message(LogMessageTypes.LOGS,
                             LogMessageSystems.CONNECTOR,
                             f"{BallData.properties[metric]}: {balldata.errors[metric]}")
        else:
            self.log_message(LogMessageTypes.LOGS,
                     LogMessageSystems.GSPRO_CONNECT,
                     f"{result}: {balldata.to_json()}")
        item = QTableWidgetItem(result)
        item.setTextAlignment(Qt.AlignHCenter|Qt.AlignVCenter)
        item.setFlags(item.flags() ^ Qt.ItemIsEditable)
        self.shot_history_table.setItem(row, 0, item)
        if not balldata.good_shot:
            item.setBackground(QColor(MainWindow.bad_shot_color))
        else:
            if balldata.putt_type is None:
                item.setBackground(QColor(MainWindow.good_shot_color))
            else:
                item.setBackground(QColor(MainWindow.good_putt_color))
        self.shot_history_table.selectRow(self.shot_history_table.rowCount()-1)

    def __find_edit_fields(self):
        layouts = (self.edit_field_layout.itemAt(i) for i in range(self.edit_field_layout.count()))
        for layout in layouts:
            if isinstance(layout, QHBoxLayout):
                edits = (layout.itemAt(i).widget() for i in range(layout.count()))
                for edit in edits:
                    if isinstance(edit, QTextEdit):
                        self.edit_fields[edit.objectName().replace('_edit', '')] = edit
                        edit.setReadOnly(True)

    def __shot_history_changed(self):
        i=1
        for metric in BallData.properties:
            item = self.shot_history_table.item(self.shot_history_table.currentRow(), i)
            if metric != BallMetrics.CLUB and metric != BallMetrics.CLUB_FACE_TO_PATH:
                self.edit_fields[metric].setPlainText(item.text())
                self.edit_fields[metric].setAlignment(Qt.AlignHCenter|Qt.AlignVCenter)
                self.edit_fields[metric].setStyleSheet(f"QTextEdit {{ background: {item.background().color().name()}; }}")
            i = i + 1
