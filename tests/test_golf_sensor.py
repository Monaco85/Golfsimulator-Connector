"""Golfsensor: Empfang, Zuordnung zum R10, Anlernen und Spielen."""
import json
import logging
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from src.ball_data import BallData
from src.golf_sensor import GolfSensorServer, read_shot, split_messages
from src.sensor_model import MATCH_SECONDS, MIN_SHOTS, SensorModel

# So schickt die Firmware einen Schlag (golfsensor/test/test_kern.cpp)
MESSAGE = json.loads(
    '{"DeviceID":"Golfsensor","Units":"Yards","ShotNumber":7,"APIversion":"1","BallData":{"Speed":93.8,"SpinAxis":0.1,'
    '"TotalSpin":6800,"Backspin":6800,"SideSpin":7,"HLA":0.1,"VLA":24.8,"CarryDistance":0},"ClubData":{"Speed":73.5,'
    '"AngleOfAttack":-0.2,"FaceToTarget":0.1,"Lie":0,"Loft":32.9,"Path":0.1,"SpeedAtImpact":73.5,"VerticalFaceImpact":0,'
    '"HorizontalFaceImpact":0,"ClosureRate":595},"ShotDataOptions":{"ContainsBallData":true,"ContainsClubData":true,'
    '"LaunchMonitorIsReady":true,"LaunchMonitorBallDetected":true,"IsHeartBeat":false},"Sensor":{"Club":"I7",'
    '"Factor":1.000,"Saturated":false,"NoBall":false}}')


def swing(rng, saturated=False, no_ball=False):
    """Sensorwerte und dazu passende R10-Werte. Der Sensor liest Tempo 8 % zu niedrig und die Fläche 3 Grad zu offen."""
    v, face, path, loft, aoa = rng.uniform(55, 90), rng.normal(0, 3), rng.normal(0, 3), rng.normal(26, 2), rng.normal(-3, 1)
    truth = {"club_speed": v, "speed": 1.33 * v, "vla": 0.75 * loft + 0.25 * aoa, "hla": 0.8 * face + 0.2 * path,
             "total_spin": 85 * v, "spin_axis": 1.5 * (face - path), "path": path, "face_to_target": face, "angle_of_attack": aoa}
    sensor = {key: float(value + rng.normal(0, 0.3)) for key, value in truth.items()}
    sensor.update(club_speed=0.92 * v, speed=0.92 * 1.4 * v, face_to_target=face + 3, hla=truth["hla"] + 2.4,
                  dyn_loft=float(loft), closure=float(rng.normal(900, 100)), club="I7", saturated=saturated, no_ball=no_ball)
    return sensor, {key: float(value) for key, value in truth.items()}


class SensorModelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path, self.now = Path(folder.name) / "sensor-schlaege.json", 0.0

    def model(self):
        return SensorModel(self.path, lambda: self.now)

    def play(self, model, count, seed=1):
        rng = np.random.default_rng(seed)
        for _ in range(count):
            sensor, r10 = swing(rng)
            model.sensor_shot(sensor, "I7")
            self.now += 2
            self.assertTrue(model.r10_shot(r10, "I7")[0]["lernen"])
            self.now += 30

    def test_learns_the_difference_to_the_r10(self):
        model = self.model()
        self.play(model, MIN_SHOTS - 1)
        sensor, r10 = swing(np.random.default_rng(99))
        self.assertEqual(model.correct(sensor, "I7")["club_speed"], sensor["club_speed"])
        self.play(model, 25, seed=2)
        errors = {key: [] for key in ("club_speed", "speed", "hla", "face_to_target")}
        rng = np.random.default_rng(50)
        for _ in range(40):
            sensor, r10 = swing(rng)
            learned = model.correct(sensor, "I7")
            for key in errors:
                errors[key].append((abs(sensor[key] - r10[key]), abs(learned[key] - r10[key])))
        for key, pairs in errors.items():
            raw, learned = np.mean(pairs, axis=0)
            self.assertLess(learned, raw / 3, key)
            self.assertLess(model.targets[key]["angelernt"], model.targets[key]["roh"] / 3)
        # Nach einem Neustart gilt dasselbe
        self.assertEqual(self.model().correct(sensor, "I7"), model.correct(sensor, "I7"))
        # Abgewählte Schläge zählen nicht mehr
        model.set_training(model.shots[0]["id"], False)
        self.assertEqual(model.targets["speed"]["anzahl"], len(model.shots) - 1)
        model.set_training(None, False)
        self.assertEqual(model.targets["speed"], {"anzahl": 0, "gilt": False})

    def test_good_sensor_is_left_alone(self):
        model, rng = self.model(), np.random.default_rng(3)
        for _ in range(20):
            sensor, r10 = swing(rng)
            r10["path"] = sensor["path"]
            model.sensor_shot(sensor, "I7")
            model.r10_shot(r10, "I7")
        self.assertFalse(model.targets["path"]["gilt"])
        sensor, _ = swing(rng)
        self.assertEqual(model.correct(sensor, "I7")["path"], sensor["path"])

    def test_only_matching_shots_are_used(self):
        model, rng = self.model(), np.random.default_rng(5)
        sensor, r10 = swing(rng)
        self.assertIsNone(model.r10_shot(r10, "I7")[0])
        model.sensor_shot(sensor, "I7")
        self.now += MATCH_SECONDS + 1
        self.assertIsNone(model.r10_shot(r10, "I7")[0])
        # Probeschwung davor: Der letzte Sensorschlag zählt, und nur einmal
        model.sensor_shot({**sensor, "club_speed": 40.0}, "I7")
        self.now += 5
        model.sensor_shot(sensor, "I7")
        self.assertEqual(model.r10_shot(r10, "I7")[0]["sensor"], sensor)
        self.assertIsNone(model.r10_shot(r10, "I7")[0])
        for changes, note in (({"saturated": True}, "Gyro am Anschlag"), ({"no_ball": True}, "ohne Ball"),
                              ({"club_speed": 20.0}, "passt nicht zusammen")):
            model.sensor_shot({**sensor, **changes}, "I7")
            shot, message = model.r10_shot(r10, "I7")
            self.assertEqual((shot["lernen"], message), (False, note))
        # R10 ohne Schlägerdaten: Ballwerte zählen, die fehlenden Schlägerwerte nicht
        model.sensor_shot(sensor, "I7")
        shot, _ = model.r10_shot({**r10, "club_speed": 0, "path": 0, "face_to_target": 0}, "I7")
        self.assertTrue(shot["lernen"])
        self.assertIsNone(shot["r10"]["path"])


class MessageTest(unittest.TestCase):
    def test_reads_only_complete_shots(self):
        shot = read_shot(MESSAGE)
        self.assertEqual((shot["club_speed"], shot["dyn_loft"], shot["club"], shot["saturated"]), (73.5, 32.9, "I7", False))
        self.assertEqual(read_shot({**MESSAGE, "Sensor": {"Factor": 1.05}})["club_speed"], 70.0)
        for broken in ({}, {"ShotDataOptions": {"IsHeartBeat": True}}, {**MESSAGE, "BallData": None},
                       {**MESSAGE, "ClubData": {"Speed": "x"}}):
            self.assertIsNone(read_shot(broken))
        self.assertEqual(split_messages('x{"a":1}{"b":{"c":2}}{"d'), ([{"a": 1}, {"b": {"c": 2}}], '{"d'))


class WindowTest(unittest.TestCase):
    def pump(self, done, seconds=5):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def test_r10_and_sensor_work_together(self):
        from src.MainWindow import MainWindow
        self.app, previous = QApplication.instance() or QApplication([]), Path.cwd()
        player = {"Code": 201, "Player": {"Handed": "RH", "Club": "I7"}}
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            Path("appdata").mkdir()
            Path("appdata/settings.json").write_text(json.dumps({
                "auto_start_all_apps": "No", "ip_address": "127.0.0.1", "port": 1, "api_version": "1", "gspro_path": "",
                "device_id": "Garmin R10 BT", "units": "Yards", "default_device": "None", "phone_capture_enabled": False}))
            window = first = second = None
            try:
                window = MainWindow(self.app)
                page, sent = window.sensor_page, []
                window.r10_simulator_shot.disconnect()
                page.simulator_shot.disconnect()
                window.r10_simulator_shot.connect(lambda ball: sent.append(("R10", ball)))
                page.simulator_shot.connect(lambda ball: sent.append(("Sensor", ball)))
                window.gspro_connection.club_selected.emit(player)
                page.port = 0
                page.enabled.setChecked(True)
                connect = lambda: socket.create_connection(("127.0.0.1", page.server.port), timeout=3)
                first = connect()
                self.assertEqual(json.loads(first.recv(1024)), player)
                # Der Ton kommt einmal je Ansprechen und erst, wenn auch der R10 misst
                beat = lambda on: first.sendall(json.dumps({"ShotDataOptions": {"IsHeartBeat": True, "LaunchMonitorIsReady": on}}).encode())
                with patch("src.SensorPage.ready_sound") as sound:
                    beat(True)
                    self.pump(lambda: page.sensor_ready)
                    self.assertEqual(sound.call_count, 0)
                    page.r10_state("WAITING")
                    page.r10_state("RECORDING")
                    page.r10_state("WAITING")
                    self.assertEqual((sound.call_count, page.ready.text()), (1, "Bereit – schlagen"))
                    beat(False)
                    self.pump(lambda: not page.sensor_ready)
                    page.sound.setChecked(False)
                    beat(True)
                    self.pump(lambda: page.sensor_ready)
                    self.assertEqual(sound.call_count, 1)
                # Zweite Verbindung ohne Abmelden der ersten, wie nach einem Reset. Nachricht kommt in zwei Teilen
                second = connect()
                self.assertEqual(json.loads(second.recv(1024)), player)
                self.pump(lambda: not page.sensor_ready)
                data = json.dumps(MESSAGE).encode()
                r10 = BallData(speed=100, club_speed=78, vla=20, hla=1, total_spin=6000, club="I7", good_shot=True)

                def strike():
                    second.sendall(data[:300])
                    time.sleep(0.05)
                    second.sendall(data[300:])
                    self.pump(lambda: page.model.waiting)
                    window.capture_r10_shot(r10, {})
                    window.forward_r10_shot(r10)
                strike()
                self.assertIn(b'"Code": 200', second.recv(1024))
                self.assertEqual([who for who, _ in sent], ["R10"])
                self.assertEqual(page.model.shots[0]["r10"]["speed"], 100)
                self.assertEqual(page.shots.rowCount(), 1)

                page.mode.setCurrentIndex(page.mode.findData("spielen"))
                strike()
                self.assertEqual([who for who, _ in sent], ["R10", "Sensor"])
                club, ball = sent[1][1].to_gspro()["ClubData"], sent[1][1].to_gspro()["BallData"]
                self.assertEqual((ball["Speed"], ball["VLA"], club["Speed"], club["AngleOfAttack"]), (93.8, 24.8, 73.5, -0.2))
                self.assertGreater(ball["Backspin"], 6000)
                self.assertEqual(len(page.model.shots), 2)

                # Beim Putten zählt nur die Kamera
                window.gspro_connection.club_selected.emit({"Code": 201, "Player": {"Club": "PT"}})
                page.sensor_shot(read_shot(MESSAGE))
                self.assertEqual(len(sent), 2)

                # Ausgeschaltet ist alles wie ohne Sensor
                page.enabled.setChecked(False)
                window.forward_r10_shot(r10)
                self.assertEqual(sent[-1][0], "R10")
                if picture := os.environ.get("SENSOR_BILD"):
                    window.main_tab.setCurrentWidget(page)
                    window.show()
                    window.grab().save(picture)
            finally:
                for client in (first, second):
                    if client:
                        client.close()
                if window:
                    window.close()
                logging.shutdown()
                os.chdir(previous)


class ServerTest(unittest.TestCase):
    def test_busy_port_is_reported(self):
        server = GolfSensorServer(0, "127.0.0.1")
        try:
            with self.assertRaises(OSError):
                GolfSensorServer(server.port, "127.0.0.1")
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
