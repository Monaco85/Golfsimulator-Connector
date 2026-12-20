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
from PySide6.QtWidgets import QApplication, QMessageBox
from src.MainWindow import MainWindow


class SimulatorConnectionTest(unittest.TestCase):
    def test_retry_connects_to_local_port_without_simulator_window(self):
        app = QApplication.instance() or QApplication([])
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory, socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.settimeout(3)
            os.chdir(directory)
            Path("appdata").mkdir()
            Path("appdata/settings.json").write_text(json.dumps({
                "auto_start_all_apps": "No", "ip_address": "127.0.0.1",
                "port": server.getsockname()[1], "api_version": "1",
                "device_id": "Garmin R10 BT", "units": "Yards", "gspro_path": "",
                "default_device": "None", "phone_capture_enabled": False,
            }), encoding="utf-8")
            window = None
            try:
                window = MainWindow(app)
                connection = window.gspro_connection
                with patch.object(QMessageBox, "warning") as warning:
                    # Beim Programmstart läuft der Simulator noch nicht: der Connector wartet, ohne Meldungsfenster
                    self.pump(app, lambda: window.gspro_status_label.text() == "Warte auf Simulator")
                    self.assertFalse(connection.connected)
                    # Sobald der Simulator seinen Anschluss öffnet, verbindet sich der Connector von selbst
                    server.listen()
                    self.pump(app, lambda: connection.connected, seconds=10)
                    client, _ = server.accept()
                    client.close()
                    self.assertFalse(warning.called)
            finally:
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)

    def test_shot_without_connection_is_not_reported_as_sent(self):
        from src.gspro_connect import GSProConnect
        from src.custom_exception import GSProNotConnected
        with self.assertRaises(GSProNotConnected):
            GSProConnect("Garmin R10 BT", "Yards", "1").launch_ball(object())

    def pump(self, app, done, seconds=5):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())
