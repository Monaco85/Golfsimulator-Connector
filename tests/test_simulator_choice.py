"""Auswahl zwischen The Clubhouse und GSPro: Standardwerte, Übernahme alter Einstellungen, Wechsel im Betrieb."""
import json
import logging
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from src.ball_data import BallData
from src.ctype_screenshot import WindowNotFoundException
from src.settings import Settings
from src.simulators import CLUBHOUSE, GSPRO, find_program

TITLE = "Golf Bitches The Clubhouse"
OLD = {"auto_start_all_apps": "No", "ip_address": "127.0.0.1", "port": 921, "api_version": "1", "gspro_path": "",
       "device_id": "Garmin R10 BT", "units": "Yards", "default_device": "None", "phone_capture_enabled": False}


class Paths:
    def __init__(self, folder):
        self.path = str(Path(folder, "settings.json"))

    def get_config_path(self, name, ext):
        return self.path


class SettingsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        # Unabhängig davon, was auf diesem PC installiert ist
        self.found = {CLUBHOUSE: "", GSPRO: ""}
        for name in ("src.settings.find_program", "src.simulators.find_program"):
            patcher = patch(name, lambda simulator: self.found[simulator])
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self, **values):
        if values:
            Path(self.folder, "settings.json").write_text(json.dumps({**OLD, **values}))
        return Settings(Paths(self.folder))

    def program(self, name):
        path = self.folder / name
        path.write_bytes(b"")
        return str(path)

    def test_new_install_plays_the_clubhouse(self):
        self.found[CLUBHOUSE] = self.program("TheClubhouse.exe")
        settings = self.settings()
        self.assertEqual((settings.simulator, settings.port, settings.grspo_window_name, settings.gspro_path),
                         (CLUBHOUSE, 921, TITLE, self.found[CLUBHOUSE]))

    def test_old_window_title_and_program_are_replaced(self):
        self.found[CLUBHOUSE] = self.program("TheClubhouse.exe")
        settings = self.settings(grspo_window_name="Golfsimulator", gspro_api_window_name="Golfsimulator", port=922)
        self.assertEqual((settings.grspo_window_name, settings.gspro_api_window_name, settings.port), (TITLE, "", 922))
        self.assertEqual(settings.gspro_path, self.found[CLUBHOUSE])

    def test_gspro_path_of_the_original_connector_is_kept_for_gspro(self):
        launcher = self.program("GSPLauncher.exe")
        settings = self.settings(grspo_window_name="GSPro", gspro_api_window_name="APIv1 Connect", gspro_path=launcher)
        self.assertEqual((settings.simulator, settings.gspro_path), (CLUBHOUSE, ""))
        settings.select_simulator(GSPRO)
        self.assertEqual((settings.gspro_path, settings.grspo_window_name, settings.gspro_api_window_name),
                         (launcher, "GSPro", "APIv1 Connect"))

    def test_each_simulator_keeps_its_own_values(self):
        settings = self.settings()
        settings.port, settings.grspo_window_name = 925, "Eigener Titel"
        settings.select_simulator(GSPRO)
        self.assertEqual((settings.port, settings.simulator_name), (921, "GSPro"))
        settings = self.settings()  # Neustart
        self.assertEqual((settings.simulator, settings.grspo_window_name), (GSPRO, "GSPro"))
        settings.select_simulator(CLUBHOUSE)
        self.assertEqual((settings.port, settings.grspo_window_name), (925, "Eigener Titel"))
        self.assertEqual((self.settings().port, self.settings().grspo_window_name), (925, "Eigener Titel"))

    def test_entered_path_survives_a_missing_file(self):
        self.assertEqual(self.settings(simulator=CLUBHOUSE, gspro_path="X:/weg/TheClubhouse.exe").gspro_path,
                         "X:/weg/TheClubhouse.exe")


    def test_rapsodo_access_is_removed(self):
        self.assertNotIn("secret", self.settings().web_api)
        settings = self.settings(device_id="Rapsodo MLM2PRO BT", web_api={"url": "", "secret": "abc", "token": ""})
        self.assertEqual((settings.device_id, "secret" in settings.web_api), ("Rapsodo MLM2PRO", False))
        self.assertNotIn("abc", Path(self.folder, "settings.json").read_text())


class FindProgramTest(unittest.TestCase):
    def test_program_next_to_the_connector_is_found(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as root:
            Path(root, "TheClubhouse").mkdir()
            Path(root, "Connector").mkdir()
            Path(root, "TheClubhouse", "TheClubhouse.exe").write_bytes(b"")
            os.chdir(Path(root, "Connector"))
            try:
                self.assertTrue(os.path.samefile(find_program(CLUBHOUSE), Path(root, "TheClubhouse", "TheClubhouse.exe")))
            finally:
                os.chdir(previous)


class SwitchTest(unittest.TestCase):
    def pump(self, done, seconds=10):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def test_switch_moves_the_connection_and_the_r10_shots(self):
        from src.MainWindow import MainWindow
        self.app, previous = QApplication.instance() or QApplication([]), Path.cwd()
        windows, clicks = set(), []

        def find_window(title):
            if title not in windows:
                raise WindowNotFoundException(title)
            return 1

        with tempfile.TemporaryDirectory() as directory, socket.create_server(("127.0.0.1", 0)) as clubhouse, \
                socket.create_server(("127.0.0.1", 0)) as gspro, \
                patch("src.ctype_screenshot.ScreenMirrorWindow.find_window", staticmethod(find_window)), \
                patch("src.worker_gspro_start.clickButton", lambda *args: clicks.append(args) or True), \
                patch("src.gspro_connection.QProcess.startDetached") as start:
            for server in (clubhouse, gspro):
                server.settimeout(10)
            os.chdir(directory)
            Path("appdata").mkdir()
            Path("GSPLauncher.exe").write_bytes(b"")
            Path("appdata/settings.json").write_text(json.dumps({
                **OLD, "simulator": CLUBHOUSE, "port": clubhouse.getsockname()[1], "grspo_window_name": TITLE,
                "gspro_api_window_name": "", "simulator_profiles": {GSPRO: {
                    "port": gspro.getsockname()[1], "gspro_path": str(Path("GSPLauncher.exe").resolve())}}}))
            window = first = second = None
            try:
                window = MainWindow(self.app)
                connection, choice = window.gspro_connection, window.simulator_choice
                self.assertEqual(window.windowTitle().split(" 1.")[0], "The Clubconnector")
                buttons = [action.isSeparator() or action.text() for action in window.toolBar.actions()]
                self.assertFalse({"Exit", "Donate", "Shop"} & set(buttons))
                with patch("src.MainWindow.QDesktopServices.openUrl") as browser:
                    window.actionWebsite.trigger()
                self.assertEqual(browser.call_args[0][0].toString(), "https://theclubhouse.monaco85.de")
                self.assertFalse(any(a is True and b is True for a, b in zip(buttons, buttons[1:])), buttons)
                self.assertNotIn("Rapsodo MLM2PRO BT", window.settings_form.launchmonitor_as_list())
                self.assertFalse(start.called)  # automatischer Start ist ausgeschaltet
                self.assertEqual([choice.itemText(i) for i in range(choice.count())], ["The Clubhouse", "GSPro"])
                self.assertFalse(any(choice.itemIcon(i).isNull() for i in range(choice.count())))
                self.assertEqual(choice.currentData(), CLUBHOUSE)

                def shot(client, speed):
                    window.forward_r10_shot(BallData(speed=speed, club_speed=70, vla=20, hla=1, total_spin=6000,
                                                     club="I7", good_shot=True))
                    client.settimeout(5)
                    message = json.loads(client.recv(4096))
                    client.sendall(b'{"Code":200,"Message":"ok"}')
                    self.assertEqual((message["BallData"]["Speed"], message["DeviceID"]), (speed, "Garmin R10 BT"))

                # The Clubhouse braucht kein Fenster, nur den Anschluss
                self.pump(lambda: connection.connected)
                clubhouse.accept()[0].close()
                first = clubhouse.accept()[0]
                shot(first, 100)

                choice.setCurrentIndex(choice.findData(GSPRO))
                choice.activated.emit(choice.currentIndex())
                self.assertFalse(connection.connected)
                self.assertEqual(first.recv(10), b"")  # alte Verbindung ist zu
                self.assertEqual(json.loads(Path("appdata/settings.json").read_text())["simulator"], GSPRO)
                # GSPro ist erst bereit, wenn sein API-Fenster offen ist
                time.sleep(2.5)
                self.app.processEvents()
                self.assertFalse(connection.connected)
                windows.update(("APIv1 Connect", TITLE))
                self.pump(lambda: connection.connected)
                second = gspro.accept()[0]
                shot(second, 90)
                messages = [window.log_table.item(row, 2).text() for row in range(window.log_table.rowCount())]
                self.assertTrue(any("Achtung: GSPro ist gewählt, aber The Clubhouse läuft" in text for text in messages))
                self.assertEqual(clicks, [])  # „Play!“ nur, wenn der Connector GSPro selbst gestartet hat

                connection.gspro_start(window.settings)
                self.assertTrue(start.call_args[0][0].endswith("GSPLauncher.exe"))
                windows.discard("APIv1 Connect")
                connection.simulator_changed()
                self.pump(lambda: clicks)
                self.assertEqual(clicks[0], ("GSPro Configuration", "Play!"))

                # Zurück zu The Clubhouse mit den eigenen Werten
                choice.setCurrentIndex(choice.findData(CLUBHOUSE))
                choice.activated.emit(choice.currentIndex())
                self.pump(lambda: connection.connected)
                self.assertEqual(window.settings.port, clubhouse.getsockname()[1])

                form = window.settings_form
                form.showEvent(None)
                form.gspro_window_name.setPlainText("kaputt")
                form.defaults_button.click()
                self.assertEqual((form.gspro_window_name.toPlainText(), form.port_edit.toPlainText()), (TITLE, "921"))
            finally:
                for client in (first, second):
                    if client:
                        client.close()
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
