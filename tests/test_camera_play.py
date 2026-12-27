"""Kamerawerte an den Simulator: nur brauchbare Werte, nur im Kameramodus, jeder Schlag einmal."""
import http.client
import json
import logging
import os
import socket
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from src.ball_data import BallData
from src.camera_shot import CLUB, FLIGHT, direction_usable, missing, simulator_values, too_late, with_direction
from src.phone_capture import PhoneCapture
from src.shot_model import TARGETS, ShotModel
from test_shot_lab import make_shot

VALUES = {"speed": 100.0, "vla": 20.0, "hla": 1.5, "total_spin": 6000.0, "club_speed": 75.0, "path": 2.0,
          "face_to_target": 1.0, "angle_of_attack": -3.0}


def goals(**changes):
    """Fertig gelernte Ziele, die immer den Wert aus VALUES vorhersagen."""
    out = {key: {"anzahl": 20, "schlaeger": {"I7": 20}, "urteil": "brauchbar", "fehler": 1.0, "fehler_durchschnitt": 3.0,
                 "kennzahlen": [], "steigung": [0.0], "versatz": value, "bereich": [value - 10, value + 10], "pruefung": []}
           for key, value in VALUES.items()}
    for key, change in changes.items():
        out[key].update(change)
    return out


class DecisionTest(unittest.TestCase):
    def test_all_flight_values_must_be_useful(self):
        values, reason = simulator_values(VALUES, goals(), "I7")
        self.assertIsNone(reason)
        self.assertEqual({key: values[key] for key in VALUES}, VALUES)
        for key in FLIGHT:
            for verdict in ("Tendenz", "zu wenig Schläge", "noch nicht brauchbar"):
                values, reason = simulator_values(VALUES, goals(**{key: {"urteil": verdict}}), "I7")
                self.assertIsNone(values)
                self.assertIn(TARGETS[key][0], reason)
        self.assertEqual(len(missing({}, "I7")), len(FLIGHT))

    def test_club_values_only_complete(self):
        values, _ = simulator_values(VALUES, goals(path={"urteil": "Tendenz"}), "I7")
        self.assertEqual([values[key] for key in CLUB], [0, 0, 0, 0])
        self.assertEqual(values["speed"], 100.0)

    def test_unknown_club_is_not_guessed(self):
        self.assertIsNone(simulator_values(VALUES, goals(), None)[0])
        self.assertIsNone(simulator_values(VALUES, goals(), "DR")[0])
        old_model = goals()
        for goal in old_model.values():
            del goal["schlaeger"]
        self.assertIsNone(simulator_values(VALUES, old_model, "I7")[0])

    def test_no_hit_and_nonsense(self):
        self.assertIn("nicht erkannt", simulator_values({}, goals(), "I7")[1])
        self.assertIsNone(simulator_values({**VALUES, "speed": -3}, goals(), "I7")[0])

    def test_late_clips_do_not_launch_a_ball(self):
        now = datetime.now(timezone.utc)
        at = lambda seconds: {"received_at": (now - timedelta(seconds=seconds)).isoformat()}
        self.assertIsNone(too_late(at(10), at(1), now))
        self.assertIn("zu spät", too_late(at(300), at(1), now))
        self.assertIn("nicht rechtzeitig", too_late(at(1), at(1), now))
        self.assertIn("unbekannt", too_late({}, at(1), now))

    def test_direction_replaces_only_what_the_camera_sees(self):
        values = {"club_speed": 75, "speed": 100, "vla": 20, "hla": 6, "total_spin": 6000, "spin_axis": 9, "path": 3, "face_to_target": 7, "angle_of_attack": -4}
        sensor = {"dyn_loft": 26, "angle_of_attack": -4}
        shot = with_direction(values, sensor, {"hla": -1.5, "face_to_target": -3, "speed": 80, "path": 9})
        self.assertEqual({key: shot[key] for key in values if shot[key] != values[key]}, {"hla": -1.5, "face_to_target": -3, "spin_axis": shot["spin_axis"]})
        self.assertTrue(-13 < shot["spin_axis"] < -8, shot)  # Fläche links der Bahn: Kurve nach links
        self.assertIsNone(with_direction(values, sensor, {"hla": 1}))
        self.assertTrue(direction_usable(goals(speed={"urteil": "Tendenz"}, face_to_target={}), "I7"))
        self.assertFalse(direction_usable(goals(hla={"urteil": "Tendenz"}), "I7"))
        self.assertFalse(direction_usable(goals(), "DR"))

    def test_model_remembers_its_clubs(self):
        rows = [(f"s{i}", {"schlaeger": "I7" if i % 2 else "DR", "r10": {"club_speed": 70 + i}},
                 {"merkmale": {name: float(i) for name in TARGETS["club_speed"][2]}}) for i in range(8)]
        self.assertEqual(ShotModel.fit_targets(rows)["club_speed"]["schlaeger"], {"I7": 4, "DR": 4})


class CameraPlayTest(unittest.TestCase):
    def pump(self, done, seconds=20):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def test_clip_becomes_one_shot_in_the_simulator(self):
        from src.MainWindow import MainWindow
        self.app, previous = QApplication.instance() or QApplication([]), Path.cwd()
        local = partial(PhoneCapture, bind="127.0.0.1", control_port=0, upload_port=0)
        with tempfile.TemporaryDirectory() as directory, socket.create_server(("127.0.0.1", 0)) as server, \
                patch("src.MainWindow.PhoneCapture", local):
            clip = (make_shot(directory, 1, 1.2) / "hinten.mp4").read_bytes()
            server.settimeout(10)
            os.chdir(directory)
            Path("appdata").mkdir()
            Path("appdata/settings.json").write_text(json.dumps({
                "auto_start_all_apps": "No", "ip_address": "127.0.0.1", "port": server.getsockname()[1], "api_version": "1",
                "gspro_path": "", "device_id": "Garmin R10 BT", "units": "Yards", "default_device": "None",
                "phone_capture_enabled": True, "phone_ball_type": "foam", "phone_trigger_source": "camera"}))
            window = clubhouse = phone = None
            try:
                window = MainWindow(self.app)
                self.assertFalse(window.settings.phone_camera_play)  # ab Werk aus
                sent, logs = [], []
                window.camera_simulator_shot.connect(sent.append)
                window.phone_log.connect(logs.append)
                self.pump(lambda: window.gspro_connection.connected)
                # Die erste Verbindung war nur die Probe, ob der Simulator schon lauscht
                server.accept()[0].close()
                clubhouse = server.accept()[0]
                clubhouse.settimeout(5)
                capture = window.phone_capture
                phone = socket.create_connection(("127.0.0.1", capture.control.server_address[1]), timeout=5)
                say = lambda message: phone.sendall((json.dumps({"code": capture.code, **message}) + "\n").encode())
                say({"type": "hello", "role": "hinten", "buffer_s": 6, "fps": 240, "club": "I7"})
                self.pump(lambda: capture.phone_details())
                window.shots_page.model.data = {"kameras": {"hinten": {"ziele": goals()}}}
                measured = []
                window.shots_page.clip_measured.connect(lambda *args: measured.append(args))

                def strike(number, announce=True, source="camera"):
                    shot = f"{source}-{number:032x}"
                    if announce:
                        say({"type": "camera_started", "shot_id": shot})
                        self.pump(lambda: Path("appdata/phone-shots", shot, "shot.json").is_file())
                        time.sleep(0.05)
                    query = {"shot": shot, "cam": "hinten", "fps": 240, "w": 360, "h": 480, "dur": 1.5, "trigger": 0.4,
                             "delay": 0, "ball_type": "foam", "club": "I7"}
                    upload = http.client.HTTPConnection("127.0.0.1", capture.upload.server_port, timeout=5)
                    upload.request("POST", "/api/upload?" + urlencode(query), clip, {"X-Capture-Code": capture.code})
                    self.assertEqual(upload.getresponse().status, 200)
                    upload.close()
                    count = len(measured)
                    self.pump(lambda: len(measured) > count)

                # Ausgeschaltet geht nichts raus
                strike(1)
                self.assertEqual(sent, [])

                window.phone_camera_play.setChecked(True)
                self.assertTrue(json.loads(Path("appdata/settings.json").read_text())["phone_camera_play"])
                self.assertIn("bereit zum Spielen", window.phone_play_status.text())
                strike(2)
                self.assertEqual(len(sent), 1, logs)
                message = json.loads(clubhouse.recv(4096))
                self.assertEqual((message["BallData"]["Speed"], message["BallData"]["VLA"], message["BallData"]["HLA"],
                                  message["BallData"]["TotalSpin"], message["ClubData"]["Speed"]), (100, 20, 1.5, 6000, 75))
                clubhouse.sendall(b'{"Code":200,"Message":"Shot received successfully"}')

                # Nachmessen nach einer Korrektur schlaegt den Ball nicht noch einmal
                folder = str(Path(window.shots_page.root, f"camera-{2:032x}"))
                results = []
                window.shots_page.measured.connect(lambda *args: results.append(args))
                window.shots_page.queue_measure(folder, "hinten")
                self.pump(lambda: results)
                window.forward_camera_shot(folder, "hinten", results[0][2])
                self.assertEqual(len(sent), 1)

                strike(3, announce=False)              # nachgereichter Clip
                strike(4, announce=False, source="test")  # Testclip
                window.gspro_connection.current_club = "PT"
                strike(5)                              # Putter
                window.gspro_connection.current_club = "I7"
                window.shots_page.model.data = {"kameras": {"hinten": {"ziele": goals(vla={"urteil": "Tendenz"})}}}
                strike(6)                              # ein Wert ist nicht brauchbar
                self.assertEqual(len(sent), 1, logs)
                refused = [text for text in logs if "nicht an den Simulator gesendet" in text]
                self.assertEqual(len(refused), 3, logs)

                # Loest der R10 aus, spielt nur der R10
                window.shots_page.model.data = {"kameras": {"hinten": {"ziele": goals()}}}
                window.phone_trigger.setCurrentIndex(window.phone_trigger.findData("r10"))
                self.assertFalse(window.phone_camera_play.isEnabled())
                r10 = []
                window.r10_simulator_shot.disconnect()
                window.r10_simulator_shot.connect(r10.append)
                window.forward_r10_shot(BallData(speed=90, club="I7", good_shot=True))
                window.forward_camera_shot(str(Path(window.shots_page.root, f"camera-{1:032x}")), "hinten", results[0][2])
                self.assertEqual((len(r10), len(sent)), (1, 1))
                if picture := os.environ.get("KAMERA_BILD"):
                    window.phone_trigger.setCurrentIndex(window.phone_trigger.findData("camera"))
                    window.main_tab.setCurrentWidget(window.shots_page)
                    window.show()
                    self.app.processEvents()
                    window.grab().save(picture)
            finally:
                for connection in (phone, clubhouse):
                    if connection:
                        connection.close()
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
