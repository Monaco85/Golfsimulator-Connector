"""Spielt der Golfsensor, kommen Richtung und Schlagfläche von der Handykamera."""
import http.client
import json
import logging
import os
import socket
import tempfile
import time
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from src.ball_data import BallData
from src.phone_capture import PhoneCapture
from test_camera_play import goals
from test_shot_lab import make_shot


class SensorCameraTest(unittest.TestCase):
    def pump(self, done, seconds=20):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def test_sensor_shot_takes_its_direction_from_the_camera(self):
        from src.MainWindow import MainWindow
        self.app, previous = QApplication.instance() or QApplication([]), Path.cwd()
        local = partial(PhoneCapture, bind="127.0.0.1", control_port=0, upload_port=0)
        with tempfile.TemporaryDirectory() as directory, socket.create_server(("127.0.0.1", 0)) as server, \
                patch("src.MainWindow.PhoneCapture", local):
            clip = (make_shot(directory, 1, 1.2) / "hinten.mp4").read_bytes()
            os.chdir(directory)
            Path("appdata").mkdir()
            Path("appdata/settings.json").write_text(json.dumps({
                "auto_start_all_apps": "No", "ip_address": "127.0.0.1", "port": server.getsockname()[1], "api_version": "1",
                "gspro_path": "", "device_id": "Garmin R10 BT", "units": "Yards", "default_device": "None", "sensor_mode": "spielen",
                "phone_capture_enabled": True, "phone_ball_type": "original", "phone_trigger_source": "r10"}))
            window = phone = None
            try:
                window = MainWindow(self.app)
                page, capture, sent = window.sensor_page, window.phone_capture, []
                self.assertTrue(window.settings.sensor_camera)
                page.simulator_shot.disconnect()
                page.simulator_shot.connect(sent.append)
                phone = socket.create_connection(("127.0.0.1", capture.control.server_address[1]), timeout=5)
                incoming = phone.makefile("rb")
                phone.sendall((json.dumps({"code": capture.code, "type": "hello", "role": "hinten", "buffer_s": 6, "fps": 240, "club": "I7"}) + "\n").encode())
                incoming.readline()
                self.pump(lambda: capture.phone_details())
                page.sensor, page.connected = object(), True
                page.club_data = {"Player": {"Club": "I7", "Handed": "RH"}}
                sensor = {"club_speed": 74.0, "speed": 98.0, "vla": 19.0, "hla": 6.0, "total_spin": 5800.0, "spin_axis": 4.0, "path": 5.0, "face_to_target": 7.0,
                          "angle_of_attack": -4.0, "dyn_loft": 26.0, "closure": 900.0, "club": "I7", "saturated": False, "no_ball": False}
                page.sensor_shot(dict(sensor))  # die Kamera hat noch nichts gelernt
                self.assertEqual([ball.hla for ball in sent], [6.0])

                window.shots_page.model.data = {"kameras": {"hinten": {"ziele": goals(speed={"urteil": "Tendenz"})}}}
                page.sensor_shot(dict(sensor))
                self.assertEqual(len(sent), 1)
                trigger = json.loads(incoming.readline())
                self.assertRegex(trigger["shot_id"], r"^r10-[a-f0-9]{32}$")  # nur das nimmt die Kamera-App an
                window.capture_r10_shot(BallData(speed=100, club_speed=76, hla=1, vla=20, club="I7", good_shot=True), {})
                folder = Path(window.shots_page.root, trigger["shot_id"])
                shot = json.loads((folder / "shot.json").read_text(encoding="utf-8"))
                self.assertEqual((shot["source"], shot["reference"]["speed"], shot["reference_match"]), ("golf_sensor", 100, "sensor_triggered_clip"))
                self.assertEqual(sum(f.is_dir() for f in folder.parent.iterdir()), 1)  # kein zweiter Clip für denselben Schlag
                query = {"shot": trigger["shot_id"], "cam": "hinten", "fps": 240, "w": 360, "h": 480, "dur": 1.5, "trigger": 1.3, "delay": 0}
                upload = http.client.HTTPConnection("127.0.0.1", capture.upload.server_port, timeout=5)
                upload.request("POST", "/api/upload?" + urlencode(query), clip, {"X-Capture-Code": capture.code})
                self.assertEqual(upload.getresponse().status, 200)
                upload.close()
                self.pump(lambda: len(sent) == 2)
                self.assertEqual((sent[1].speed, sent[1].total_spin, sent[1].hla, page.held), (98, 5800, 1.5, None))

                # Luftball: Der Sensor holt immer einen Clip, auch beim Anlernen, ohne Modell und im Kameramodus
                window.shots_page.model.data = {}
                capture.ball_type, capture.trigger_source = "foam", "camera"
                for mode in ("spielen", "lernen"):
                    window.settings.sensor_mode = mode
                    page.sensor_shot(dict(sensor, no_ball=True))
                    self.assertIsNone(page.held)
                    trigger = json.loads(incoming.readline())
                    shot = json.loads((folder.parent / trigger["shot_id"] / "shot.json").read_text(encoding="utf-8"))
                    self.assertEqual((trigger["type"], trigger["pre"], shot["source"], shot["ball_type"]), ("trigger", 4.0, "golf_sensor", "foam"))
                self.assertEqual(len(sent), 3)  # beim Spielen fliegt der Ball sofort, beim Anlernen gar nicht
                count = sum(f.is_dir() for f in folder.parent.iterdir())
                capture.camera_shots["camera-" + 32 * "a"] = time.monotonic()  # das Handy war schneller: kein zweiter Clip
                page.sensor_shot(dict(sensor, no_ball=True))
                self.assertEqual(sum(f.is_dir() for f in folder.parent.iterdir()), count)
                capture.ball_type = "original"  # Originalball im Kameramodus: unverändert kein Clip vom Sensor
                page.sensor_shot(dict(sensor))
                self.assertEqual(sum(f.is_dir() for f in folder.parent.iterdir()), count)
                page.sensor = None
            finally:
                if phone:
                    phone.close()
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
