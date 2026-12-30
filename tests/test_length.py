"""Länge im Simulator: Prozent gelten für die Carry, Putts und gemessene Werte bleiben unverändert."""
import json
import logging
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from src.MainWindow import MainWindow
from src.ball_data import BallData, PuttType
from src.ball_flight import carry, speed_for_length
from src.gspro_connect import GSProConnect
from src.settings import LaunchMonitor

SHOTS = {"DR": (143, 12.5, 2700), "I7": (105, 20, 6500), "LW": (20, 33, 2500), "dünn": (60, 3, 1500)}


def ball(club, speed, vla, spin, **values):
    return BallData(club=club, speed=speed, vla=vla, total_spin=spin, good_shot=True, **values)


class FlightTest(unittest.TestCase):
    def test_carry_like_the_clubhouse(self):
        # Eisen 7 mit diesen Werten: 133 m Carry im Spiel bei 5 m Gefälle
        self.assertAlmostEqual(carry(105, 20, 6500), 129.4, delta=1)

    def test_percent_means_carry(self):
        for name, (speed, vla, spin) in SHOTS.items():
            for percent in (-10, -5, 1, 5, 10):
                with self.subTest(name=name, percent=percent):
                    longer = carry(speed_for_length(speed, vla, spin, percent), vla, spin)
                    self.assertAlmostEqual(longer / carry(speed, vla, spin), 1 + percent / 100, delta=.005)

    def test_limits(self):
        self.assertEqual(speed_for_length(105, 20, 6500, 0), 105)
        self.assertEqual(speed_for_length(0, 20, 6500, 10), 0)
        self.assertEqual(speed_for_length(105, 20, 6500, 50), speed_for_length(105, 20, 6500, 10))
        self.assertGreater(speed_for_length(40, -2, 500, 10), 40)


class SendTest(unittest.TestCase):
    def sent(self, shot, percent):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            got = []

            def simulator():
                client, _ = server.accept()
                with client:
                    got.append(json.loads(client.recv(4096)))
                    client.sendall(b'{"Code":200}')

            thread = threading.Thread(target=simulator)
            thread.start()
            connection = GSProConnect("Garmin R10 BT", "Yards", "1")
            connection.length_percent = percent
            connection.init_socket(*server.getsockname())
            connection.launch_ball(shot)
            thread.join(5)
            connection.terminate_session()
        return got[0]["BallData"]

    def test_simulator_gets_longer_shot_and_measurement_stays(self):
        shot = ball("I7", 105.0, 20.0, 6500.0, hla=1.5, spin_axis=3.0)
        data = self.sent(shot, 10)
        self.assertGreater(data["Speed"], 110)
        self.assertEqual((data["VLA"], data["HLA"], data["TotalSpin"], data["SpinAxis"]), (20.0, 1.5, 6500.0, 3.0))
        self.assertEqual(shot.speed, 105.0)
        self.assertEqual(self.sent(shot, 0)["Speed"], 105.0)

    def test_putts_stay(self):
        putt = ball("PT", 5.0, 0, 0)
        self.assertEqual(self.sent(putt, 10)["Speed"], 5.0)
        putt.putt_type, putt.club = PuttType.WEBCAM, None
        self.assertEqual(self.sent(putt, 10)["Speed"], 5.0)


class WindowTest(unittest.TestCase):
    def window(self, **settings):
        for handler in logging.root.handlers[:]:  # sonst hält das vorige Fenster seine Protokolldatei offen
            logging.root.removeHandler(handler)
            handler.close()
        Path("appdata").mkdir(exist_ok=True)
        path = Path("appdata/settings.json")
        if settings:
            path.write_text(json.dumps({
                "auto_start_all_apps": "No", "ip_address": "127.0.0.1", "port": 9, "api_version": "1",
                "device_id": LaunchMonitor.R10_BT, "units": "Yards", "gspro_path": "", "default_device": "None",
                "phone_capture_enabled": False, **settings}), encoding="utf-8")
        return MainWindow(QApplication.instance() or QApplication([]))

    def test_choice_is_applied_and_remembered(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            try:
                window = self.window(length_percent="viel")  # unbrauchbarer Wert: wie gemessen
                self.assertEqual(window.length_choice.currentData(), 0)
                window.length_choice.setCurrentIndex(window.length_choice.findData(7))
                window.length_choice.activated.emit(window.length_choice.currentIndex())
                self.assertEqual(window.gspro_connection.gspro_connect.length_percent, 7)
                window.close()
                window = self.window()
                self.assertEqual(window.length_choice.currentData(), 7)
                self.assertEqual(window.gspro_connection.gspro_connect.length_percent, 7)
                self.assertTrue(window.length_choice.isEnabled())
                window.close()
                window = self.window(device_id=LaunchMonitor.RELAY_SERVER)
                self.assertFalse(window.length_choice.isEnabled())
                window.close()
            finally:
                logging.shutdown()
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
