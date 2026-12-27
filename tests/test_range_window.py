"""Driving Range: Schläge von Sensor und R10, Rohdaten und Schlägerwahl ohne Simulator, dazu die echte 3D-Seite."""
import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Unsichtbar („offscreen“) gibt es kein WebGL, und die 3D-Seite bliebe ungeprüft
os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")
from PySide6.QtCore import QCoreApplication, Qt
QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
from PySide6.QtWidgets import QApplication
from src.ball_data import BallData
from src.golf_sensor import CLUBS
from src.graphics import ALLOW, FLAGS, allow_webgl
from src.RangeWindow import NAMES, PAGE, RangeWindow, earlier
from src.sensor_model import SensorModel
from src.sensor_raw import FOLDER, save_raw
from src.SensorPage import SensorPage

SENSOR = {"club_speed": 74.0, "speed": 98.0, "vla": 19.0, "hla": 2.0, "total_spin": 5800.0, "spin_axis": 4.0, "path": 5.0, "face_to_target": 2.0,
          "angle_of_attack": -4.0, "dyn_loft": 26.0, "closure": 900.0, "club": "I7", "saturated": False, "no_ball": False}
R10 = dict(speed=102, club_speed=76, vla=17, hla=-1, total_spin=5200, spin_axis=-3, path=4, face_to_target=0, angle_of_attack=1, club="I7", good_shot=True)


def raw_swing(kind="schlag"):
    """Künstlicher Schwung mit einem Eisen 7, so wie GolfSensor.raw ihn meldet."""
    swing = json.loads((Path(__file__).parent / "range-schwung.json").read_text(encoding="utf-8"))
    return {"id": 1, "count": swing["count"], "kind": kind, "acc": swing["acc"], "gyro": swing["gyro"], "data": base64.b64decode(swing["data"])}


class RangeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, done, seconds=20):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done())

    def page(self, directory):
        class Kept:
            sensor_enabled, sensor_mode, sensor_sound, sensor_camera = False, "lernen", False, True
        page = SensorPage(Kept(), Path(directory) / "sensor-schlaege.json")
        page.seen = []
        page.range_shot.connect(lambda shot: page.seen.append(("schlag", shot)))
        page.range_r10.connect(lambda shot_id, values: page.seen.append(("r10", shot_id, values)))
        page.range_raw.connect(lambda shot_id, raw: page.seen.append(("roh", shot_id, raw["kind"])))
        return page

    def test_shots_find_their_r10_values_and_raw_data(self):
        with tempfile.TemporaryDirectory() as directory:
            page = self.page(directory)
            # Ohne Sensor steht der R10 allein, sofort
            page.r10_shot(BallData(**R10))
            self.assertEqual([(kind, shot["quelle"], shot["flug"]["speed"]) for kind, shot in page.seen], [("schlag", "r10", 102)])
            page.seen.clear()

            page.sensor, page.connected = object(), True
            page.sensor_shot(dict(SENSOR))
            page.r10_shot(BallData(**R10))
            page.save_swing(raw_swing())
            page.save_swing(raw_swing("ohne"))
            self.assertEqual([entry[0] for entry in page.seen], ["schlag", "r10", "roh", "roh"])
            shot = page.seen[0][1]
            self.assertEqual((shot["quelle"], shot["club"], shot["r10"], shot["flug"]["speed"]), ("sensor", "I7", None, 98))
            self.assertEqual((page.seen[1][1], page.seen[1][2]["speed"]), (shot["id"], 102))
            self.assertEqual([entry[1:] for entry in page.seen[2:]], [(shot["id"], "schlag"), (None, "ohne")])
            page.seen.clear()

            # R10 zuerst, Sensor kurz danach: ein Schlag mit beiden Werten
            page.r10_shot(BallData(**R10))
            page.sensor_shot(dict(SENSOR))
            self.assertEqual([(entry[0], entry[1]["quelle"], entry[1]["r10"]["speed"]) for entry in page.seen], [("schlag", "sensor", 102)])
            page.seen.clear()

            # R10 meldet, der Sensor nicht: nach der Wartezeit allein
            with patch("src.SensorPage.EARLY_SECONDS", 0):
                page.r10_shot(BallData(**R10))
                self.assertEqual(page.seen, [])
                self.pump(lambda: page.seen)
            self.assertEqual([entry[1]["quelle"] for entry in page.seen], ["r10"])
            page.seen.clear()

            # Späte Rohdaten gehören nicht mehr zum letzten Schlag, Putts nicht auf die Range
            page.sensor_shot(dict(SENSOR))
            page.range_at -= 120
            page.save_swing(raw_swing())
            self.assertEqual(page.seen[-1][:2], ("roh", None))
            page.club_data, count = {"Player": {"Club": "PT", "Handed": "RH"}}, len(page.seen)
            page.sensor_shot(dict(SENSOR))
            page.r10_shot(BallData(**R10))
            self.assertEqual(len(page.seen), count)
            json.dumps([entry for entry in page.seen])
            page.sensor = None
            page.deleteLater()

    def test_a_shot_waits_for_the_direction_of_the_camera(self):
        with tempfile.TemporaryDirectory() as directory:
            page, asked, played = self.page(directory), [], []
            page.settings.save = lambda: None
            page.sensor, page.connected, page.settings.sensor_mode = object(), True, "spielen"
            page.club_data = {"Player": {"Club": "I7", "Handed": "RH"}}
            page.simulator_shot.connect(lambda ball: played.append(ball.hla))
            page.camera_wanted = lambda club: asked.append(club) or True
            page.sensor_shot(dict(SENSOR))
            page.r10_shot(BallData(**R10))
            page.save_swing(raw_swing())
            self.assertEqual((asked, played, page.seen), (["I7"], [], []))
            page.camera_done({**SENSOR, "hla": -4.0, "face_to_target": -5.0})
            self.assertEqual(played, [-4.0])
            self.assertEqual([entry[0] for entry in page.seen], ["schlag", "roh"])
            self.assertEqual((page.seen[0][1]["flug"]["hla"], page.seen[0][1]["r10"]["speed"], page.seen[1][1]), (-4.0, 102, page.seen[0][1]["id"]))
            page.camera_done({**SENSOR, "hla": 9.0})  # zu spät: kein zweiter Ball
            # Ohne Antwort der Kamera fliegt der Ball mit den Werten des Sensors, ebenso wenn schon der nächste Schlag kommt
            page.camera_timer.setInterval(50)
            page.sensor_shot(dict(SENSOR))
            self.pump(lambda: len(played) == 2)
            page.sensor_shot(dict(SENSOR))
            page.sensor_shot({**SENSOR, "hla": 3.0})
            self.assertEqual(played, [-4.0, 2.0, 2.0])
            page.camera_wanted = lambda club: False
            page.sensor_shot({**SENSOR, "hla": 5.0})
            self.assertEqual(played, [-4.0, 2.0, 2.0, 3.0, 5.0])
            page.sensor = None
            page.deleteLater()

    def test_earlier_shots(self):
        with tempfile.TemporaryDirectory() as directory:
            model = SensorModel(Path(directory) / "sensor-schlaege.json")
            model.sensor_shot(dict(SENSOR), "I7")
            model.r10_shot({key: value for key, value in R10.items()}, "I7")
            save_raw(Path(directory) / FOLDER, raw_swing(), datetime.now())
            (Path(directory) / FOLDER / "fremd.csv").write_text("x")
            shots, raw = earlier(model, Path(directory) / FOLDER)
            self.assertEqual((len(shots), shots[0]["flug"]["speed"], len(raw)), (1, 98, 1))
            self.assertEqual(earlier(model, Path(directory) / "fehlt")[1], [])
            json.dumps([shots, raw])

    def test_webgl_lock_is_lifted_and_other_flags_stay(self):
        for before, after in (("", ALLOW), ("--x", f"--x {ALLOW}"), (f"{ALLOW} --x", f"{ALLOW} --x")):
            with patch.dict(os.environ, {FLAGS: before}):
                allow_webgl()
                self.assertEqual(os.environ[FLAGS], after)

    @unittest.skipUnless(sys.platform == "win32", "nur Windows")
    def test_webgl_runs_without_a_real_graphics_card(self):
        """Mit der Ersatzgrafik von Windows sperrt Chromium WebGL2. Die Einstellung gilt je Prozess, daher ein eigener."""
        script = """if 1:
            import os, sys
            from PySide6.QtCore import QCoreApplication, Qt, QTimer
            from src.graphics import allow_webgl
            if sys.argv[1] == "ja": allow_webgl()
            QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
            from PySide6.QtWidgets import QApplication
            from src.RangeWindow import RangeWindow
            app, texts = QApplication([]), []
            window = RangeWindow()
            window.setAttribute(Qt.WA_ShowWithoutActivating)
            window.log.connect(texts.append)
            window.show()
            def done(value):
                print("GRAFIK", value, texts, flush=True)
                os._exit(0)
            ask = lambda: window.view.page().runJavaScript("!!document.createElement('canvas').getContext('webgl2') + ' ' + document.getElementById('ladetext').textContent", 0, done)
            window.view.loadFinished.connect(lambda ok: QTimer.singleShot(1500, ask))
            QTimer.singleShot(40000, lambda: done("Zeit abgelaufen"))
            app.exec()"""
        env = {**os.environ, "QSG_RHI_PREFER_SOFTWARE_RENDERER": "1", "PYTHONIOENCODING": "utf-8", "QT_QPA_PLATFORM": "windows"}
        env.pop("QTWEBENGINE_CHROMIUM_FLAGS", None)
        runs = [subprocess.Popen([sys.executable, "-c", script, allowed], env=env, cwd=Path(__file__).resolve().parents[1],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) for allowed in ("ja", "nein")]
        good, bad = (next(line for line in run.communicate(timeout=60)[0].decode("utf-8").splitlines() if line.startswith("GRAFIK")) for run in runs)
        message = "GRAFIK false Die 3D-Grafik startet auf diesem PC nicht. Grafikkarte: "
        self.assertIn(message, bad)
        if not good.startswith("GRAFIK true"):
            self.assertIn(message, good)
            self.skipTest("Dieser Rechner hat gar keine 3D-Grafik, etwa der von GitHub")

    def test_every_club_has_a_name(self):
        self.assertEqual(set(NAMES), set(CLUBS))

    def ask(self, window, script):
        """Wert eines Ausdrucks auf der Seite, auch wenn er erst später feststeht."""
        page, got = window.view.page(), []
        page.runJavaScript(f"window.antwort = undefined; Promise.resolve({script}).then(x => window.antwort = JSON.stringify(x ?? null), e => window.antwort = JSON.stringify('FEHLER ' + e.message)); 0")
        deadline = time.monotonic() + 40
        while not got and time.monotonic() < deadline:
            page.runJavaScript("window.antwort", 0, lambda value: got.append(value) if value else None)
            for _ in range(10):
                self.app.processEvents()
                time.sleep(0.005)
        self.assertTrue(got, script)
        return json.loads(got[0])

    def test_the_real_page_plays_shots_and_swings(self):
        self.assertTrue(PAGE.is_file())
        window, errors = RangeWindow(), []
        window.log.connect(errors.append)
        # Vor dem Laden gemeldet: muss warten und trotzdem ankommen
        window.shot({"id": "1", "club": "I7", "links": False, "quelle": "sensor", "flug": SENSOR, "werte": SENSOR, "r10": None})
        window.show()
        self.pump(lambda: window.ready or errors, 40)
        if self.ask(window, "!!document.createElement('canvas').getContext('webgl2')") is not True:
            window.close()
            self.skipTest("Dieser Rechner kann kein WebGL2")
        self.assertIsNone(self.ask(window, "Schwung3D.bereit.then(() => null)"))
        self.pump(lambda: self.ask(window, "Schwung3D.stand()")["anzahl"] == 1)
        state = self.ask(window, "Schwung3D.stand()")
        self.assertEqual((state["modus"], state["schlag"]["nachgestellt"], state["schlag"]["carryR10"]), ("range", True, None))
        self.assertTrue(110 < state["schlag"]["carry"] < 125, state)
        window.r10("1", {key: value for key, value in R10.items() if key not in ("club", "good_shot")})
        self.assertGreater(self.ask(window, "Schwung3D.stand()")["schlag"]["carryR10"], 100)
        # Rohdaten ersetzen den nachgestellten Schwung und laufen, sobald der Ball liegt
        still = {**raw_swing(), "data": struct.pack("<H6h", 1000, 0, 0, 1024, 0, 0, 0) * 3000}
        window.raw("1", still)  # passt nicht zu 74 mph: Der nachgestellte Schwung bleibt
        self.assertTrue(self.ask(window, "Schwung3D.stand()")["schlag"]["nachgestellt"])
        window.raw("1", raw_swing())
        # Der gemessene Schwung liegt bereit, der Ball fliegt mit dem alten zu Ende
        self.pump(lambda: self.ask(window, "Schwung3D.stand()")["schlag"]["liegtBereit"])
        self.assertTrue(self.ask(window, "Schwung3D.stand()")["schlag"]["nachgestellt"])
        self.assertEqual(self.ask(window, "Schwung3D.vorspulen(16).then(() => new Promise(r => setTimeout(() => r(Schwung3D.stand()), 300)))")["modus"], "schwung")
        self.assertFalse(self.ask(window, "Schwung3D.stand()")["schlag"]["nachgestellt"])
        self.assertTrue(65 < self.ask(window, "Schwung3D.werte()")["schlaegerTempo"] * 2.23694 < 85)
        window.shot({"id": None, "club": "DR", "links": True, "quelle": "r10", "flug": {**SENSOR, "speed": 140, "vla": 13, "club_speed": 98, "path": None}})
        self.pump(lambda: self.ask(window, "Schwung3D.stand()")["nr"] == 1)
        state = self.ask(window, "Schwung3D.stand()")
        self.assertEqual((state["modus"], state["schlag"]["club"], state["schlag"]["quelle"]), ("range", "DR", "r10"))
        window.show_club("SW", "")
        self.assertEqual(self.ask(window, "document.getElementById('rclub').value"), "SW")
        self.assertEqual(errors, [])
        window.close()
        window.deleteLater()


if __name__ == "__main__":
    unittest.main()
