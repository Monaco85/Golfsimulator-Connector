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
                "default_device": "None",
            }), encoding="utf-8")
            window = None
            try:
                window = MainWindow(app)
                connection = window.gspro_connection
                with patch.object(QMessageBox, "warning") as warning:
                    connection.connect_to_gspro()
                    self.pump(app, lambda: warning.called)
                    self.assertTrue(window.gspro_connect_button.isEnabled())
                    server.listen()
                    connection.connect_to_gspro()
                    self.pump(app, lambda: connection.connected)
                    client, _ = server.accept()
                    client.close()
            finally:
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)

    def pump(self, app, done):
        deadline = time.monotonic() + 5
        while not done() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())
