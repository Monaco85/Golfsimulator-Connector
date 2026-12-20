import logging
import os
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from threading import Thread
from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QShowEvent, QFont, QColor, QPalette
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QTableWidgetItem, QTextEdit)
from src.SettingsForm import SettingsForm
from src.MainWindow_ui import Ui_MainWindow
from src.appdata import AppDataPaths
from src.ball_data import BallData, BallMetrics
from src.device_launch_monitor_bluetooth_mlm2pro import DeviceLaunchMonitorBluetoothMLM2PRO
from src.device_launch_monitor_bluetooth_r10 import DeviceLaunchMonitorBluetoothR10
from src.device_launch_monitor_relay_server import DeviceLaunchMonitorRelayServer
from src.devices import Devices
from src.log_message import LogMessage, LogMessageSystems, LogMessageTypes
from src.phone_capture import BALL_TYPES, CAMERAS, PhoneCapture
from src.DebugWindow import DebugWindow
from src.putting_settings import PuttingSettings
from src.settings import Settings, LaunchMonitor
from src.PuttingForm import PuttingForm
from src.gspro_connection import GSProConnection
from src.device_launch_monitor_screenshot import DeviceLaunchMonitorScreenshot
from src.putting import Putting
from src.training_export import club_code, export_training_data, read_record, recorded_shots, save_shot_outcome


@dataclass
class LogTableCols:
    date = 0
    system = 1
    message = 2


class MainWindow(QMainWindow, Ui_MainWindow):
    training_export_finished = Signal(object, object)
    r10_simulator_shot = Signal(object)
    phone_log = Signal(str)
    version = '1.0 (auf Basis von V1.04.51)'
    app_name = 'Golfsimulator Connector'
    good_shot_color = '#62ff00'
    good_putt_color = '#fbff00'
    bad_shot_color = '#ff3800'
    corrected_value_color = '#ffa500'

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
        self.debug_window = None
        self.__setup_phone_group()
        self.training_export_finished.connect(self.__training_export_finished)
        self.phone_timer = QTimer(self)
        self.phone_timer.timeout.connect(self.__update_phone_status)
        self.phone_timer.start(1000)
        self.__setup_phone_capture()
        self.gspro_connection = GSProConnection(self)
        self.r10_simulator_shot.connect(self.gspro_connection.send_shot_worker.run)
        self.phone_log.connect(lambda text: self.log_message(LogMessageTypes.LOGS, "Handy", text))
        self.phone_log.connect(self.__debug_log)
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
        self.actionExit.triggered.connect(self.__exit)
        self.actionAbout.triggered.connect(self.__about)
        self.actionSettings.triggered.connect(self.__settings)
        self.actionDonate.triggered.connect(self.__donate)
        self.actionShop.triggered.connect(self.__shop)
        self.gspro_connect_button.clicked.connect(self.__gspro_connect)
        self.main_tab.setCurrentIndex(0)
        #self.log_table.horizontalHeader().setStretchLastSection(True)
        self.log_table.setHorizontalHeaderLabels(['Date', 'Type', 'System', 'Message'])
        self.log_table.setColumnWidth(LogTableCols.date, 120)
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
        # Der Connector startet The Clubhouse und verbindet sich gleich beim Programmstart, ohne auf einen Platz zu warten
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

    def __setup_phone_group(self):
        """Handy-Schlagerkennung als eigener Block im Hauptfenster; Änderungen gelten und speichern sofort."""
        group = QGroupBox("Handy-Schlagerkennung", self.connector_tab)
        form = QFormLayout(group)
        self.phone_enabled = QCheckBox("Handyverbindung im lokalen WLAN erlauben")
        self.phone_enabled.setChecked(self.settings.phone_capture_enabled)
        self.phone_ball_type = QComboBox()
        for value, label in BALL_TYPES.items():
            self.phone_ball_type.addItem(label, value)
        self.phone_ball_type.setCurrentIndex(max(0, self.phone_ball_type.findData(self.settings.phone_ball_type)))
        self.phone_trigger = QComboBox()
        self.phone_trigger.addItem("Garmin R10", "r10")
        self.phone_trigger.addItem("Handykamera", "camera")
        self.phone_trigger.setCurrentIndex(max(0, self.phone_trigger.findData(self.settings.phone_trigger_source)))
        self.phone_training_club = QLineEdit(self.settings.phone_training_club)
        self.phone_training_club.setPlaceholderText("z. B. I7 · leer = Simulator")
        self.phone_code = QLineEdit(self.settings.phone_capture_code, readOnly=True)
        self.phone_status = QLabel()
        self.phone_status.setWordWrap(True)
        buttons = QHBoxLayout()
        mark_misshit_button = QPushButton("Misshit markieren")
        mark_misshit_button.clicked.connect(self.__mark_misshit)
        self.training_export_button = QPushButton("Trainingsdaten exportieren")
        self.training_export_button.clicked.connect(self.__export_training_data)
        debug_button = QPushButton("Debugger")
        debug_button.setToolTip("Live-Bild der Handys, Kamerastatus und Auswertung jedes Clips")
        debug_button.clicked.connect(self.__open_debugger)
        buttons.addWidget(mark_misshit_button)
        buttons.addWidget(self.training_export_button)
        buttons.addWidget(debug_button)
        form.addRow(self.phone_enabled)
        form.addRow("Balltyp", self.phone_ball_type)
        form.addRow("Aufnahmeauslöser", self.phone_trigger)
        form.addRow("Trainingsschläger", self.phone_training_club)
        form.addRow("Verbindungscode", self.phone_code)
        form.addRow(self.phone_status)
        form.addRow(buttons)
        self.horizontalLayout_8.addWidget(group)
        self.phone_enabled.toggled.connect(self.__phone_settings_changed)
        self.phone_ball_type.currentIndexChanged.connect(self.__phone_settings_changed)
        self.phone_trigger.currentIndexChanged.connect(self.__phone_settings_changed)
        self.phone_training_club.editingFinished.connect(self.__phone_settings_changed)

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

    def __open_debugger(self):
        if self.debug_window is None:
            self.debug_window = DebugWindow(lambda: self.phone_capture,
                                            os.path.join(self.app_paths.app_data_path, "phone-shots"))
        if not self.settings.phone_capture_enabled:
            self.debug_window.add_log("Handyverbindung ist aus: Live-Bild erst nach dem Einschalten")
        self.debug_window.reload_shots()
        self.debug_window.show()
        self.debug_window.raise_()
        self.debug_window.activateWindow()

    def __clip_ready(self, folder, role):
        # laeuft im Upload-Thread; DebugWindow reicht es per Signal in den GUI-Thread weiter
        window = self.debug_window
        if window is not None:
            window.clip_ready(folder, role)

    def __debug_log(self, text):
        if self.debug_window is not None:
            self.debug_window.add_log(text)

    def __mark_misshit(self):
        source = os.path.join(self.app_paths.app_data_path, "phone-shots")
        captures = []
        for folder in recorded_shots(source):
            if not any((folder / f"{role}.mp4").is_file() for role in CAMERAS):
                continue
            shot = read_record(folder / "shot.json")
            mark = read_record(folder / "annotation.json")
            captures.append((shot.get("received_at") or "", folder, shot, mark))
        if not captures:
            QMessageBox.information(self, "Misshits", "Es ist noch kein Handyclip angekommen.")
            return
        choices = {}
        for at, folder, shot, mark in sorted(captures, reverse=True)[:50]:
            club = mark.get("club") or shot.get("club") or "Schläger offen"
            status = " · Misshit" if mark.get("outcome") == "misshit" else ""
            choices[f"{at} · {club}{status} · {folder.name[-8:]}"] = (folder, club, mark)
        selection, ok = QInputDialog.getItem(self, "Misshits", "Aufnahme wählen (neueste zuerst)",
                                             list(choices), 0, False)
        if not ok:
            return
        folder, previous_club, mark = choices[selection]
        if mark.get("outcome") == "misshit":
            action, ok = QInputDialog.getItem(self, "Misshit", "Markierung bearbeiten",
                                              ["Schläger korrigieren", "Markierung entfernen"], 0, False)
            if not ok:
                return
            if action == "Markierung entfernen":
                try:
                    save_shot_outcome(folder, "unmarked")
                except (OSError, ValueError) as error:
                    QMessageBox.warning(self, "Misshit", str(error))
                return
        default = club_code(previous_club) or club_code(self.settings.phone_training_club)
        if not default:
            default = club_code(self.gspro_connection.current_club) or ""
        club, ok = QInputDialog.getText(self, "Misshit markieren", "Tatsächlich benutzter Schläger", text=default)
        if ok:
            try:
                save_shot_outcome(folder, "misshit", club)
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Misshit", str(error))
                return
            self.statusBar().showMessage(f"Misshit für {club_code(club)} gespeichert", 5000)

    def __export_training_data(self):
        destination = QFileDialog.getExistingDirectory(self, "Zielordner für Trainingsdaten auswählen")
        if not destination:
            return
        self.training_export_button.setEnabled(False)
        self.training_export_button.setText("Export läuft …")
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
        self.training_export_button.setEnabled(True)
        self.training_export_button.setText("Trainingsdaten exportieren")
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

    def __update_phone_status(self):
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
        if self.phone_capture:
            try:
                self.phone_capture.trigger_r10(ball_data, raw_metrics)
            except (OSError, ValueError):
                logging.exception("R10-Referenz konnte nicht gespeichert werden")

    @Slot(object)
    def forward_r10_shot(self, ball_data):
        if self.phone_capture is None or self.phone_capture.trigger_source != "camera":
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
            self.launch_monitor_groupbox.setTitle(f"{self.settings.device_id} Launch Monitor")

    def __restart_connector(self):
        self.launch_monitor.resume()

    def shot_sent(self, balldata):
        self.__add_shot_history_row(balldata)

    def __pause_connector(self):
        self.launch_monitor.pause()

    def __exit(self):
        self.close()

    def closeEvent(self, event: QShowEvent) -> None:
        self.phone_timer.stop()
        if self.debug_window is not None:
            self.debug_window.close()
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

    def __donate(self):
        url = "https://ko-fi.com/springbok_dev"
        webbrowser.open(url, new=2) # 2 = open in new tab

    def __shop(self):
        url = "https://cascadia3dpd.com"
        webbrowser.open(url, new=2) # 2 = open in new tab

    def __gspro_connect(self):
        if self.gspro_connection.connected:
            self.gspro_connection.disconnect_by_user()
        else:
            self.gspro_connection.connect_to_gspro()

    def __about(self):
        QMessageBox.information(self, "About", f"{MainWindow.app_name}\nVersion: {MainWindow.version}\n\nUmgebaut aus dem MLM2PRO-GSPro-Connector von springbok,\nLizenz GPL-3.0 (siehe LICENSE und AENDERUNGEN.md).")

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
                palette = self.edit_fields[metric].palette()
                palette.setColor(QPalette.Base, item.background().color())
                self.edit_fields[metric].setPalette(palette)
            i = i + 1
