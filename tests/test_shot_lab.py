"""Handyauswertung an kuenstlichen Clips: Treffer, Schlaegerkopf, Korrektur und Lernen."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from src.club_tracking import to_rel
from src.erststart import uebernehme
from src.shot_analysis import current_measurement, live_check, measure, read_json, write_json
from src.shot_model import ShotModel, effective_shot, fit_target, update_annotation, verdict

FPS, SIZE, BALL, DIAM = 240, (360, 480), (150, 260), 12
IMPACT, TRIGGER, FRAMES = 200, 330, 360


def head_at(frame, step):
    """Kopfmitte im Bild: gerade Bahn von links oben, bei IMPACT am Ball."""
    k = frame - IMPACT
    return BALL[0] - 12 + k * step * DIAM, BALL[1] - 4 + k * 0.4 * DIAM


def make_shot(root, number, step, impact=True, ball=(235, 235, 235)):
    folder = Path(root) / f"r10-{number:032x}"
    folder.mkdir()
    noise = np.random.default_rng(number)
    writer = cv2.VideoWriter(str(folder / "hinten.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), FPS, SIZE)
    base = noise.integers(18, 26, (SIZE[1], SIZE[0], 3), np.uint8)
    for frame in range(FRAMES):
        image = base.copy()
        if impact and -9 < frame - IMPACT < 12:
            x, y = head_at(frame, step)
            cv2.ellipse(image, (int(x), int(y)), (9, 14), 0, 0, 360, (120, 120, 120), -1)
        if frame < IMPACT or not impact:
            cv2.circle(image, BALL, DIAM // 2, ball, -1)
        elif frame < IMPACT + 5:
            start = np.array(BALL) + (frame - IMPACT + 0.3) * np.array([2.2 * DIAM, -0.8 * DIAM])
            end = start + np.array([1.6 * DIAM, -0.58 * DIAM])
            cv2.line(image, tuple(map(int, start)), tuple(map(int, end)), ball, DIAM - 2)
        writer.write(image)
    writer.release()
    write_json(folder / "hinten.json", {"dur": FRAMES / FPS, "trigger": TRIGGER / FPS, "fps": FPS, "w": SIZE[0], "h": SIZE[1]})
    write_json(folder / "shot.json", {"received_at": f"2026-12-20T12:00:{number:02d}+00:00", "club": "I7",
                                      "ball_type": "original", "source": "garmin_r10",
                                      "reference": {"speed": 60 + 20 * step, "club_speed": 40 + 20 * step, "vla": 20.0}})
    return folder


def mark_heads(folder, step):
    impact = read_json(folder / "messung-hinten.json")["treffer_bild"]
    write_json(folder / "marken-hinten.json",
               {"kopf": {str(impact + k): list(head_at(impact + k, step)) for k in range(-4, 0)}})


# Farben (BGR) aus dem Live-Bild der Handykamera
RED, ORANGE_RED, ORANGE = (57, 42, 247), (40, 73, 190), (24, 129, 174)


class ShotLabTest(unittest.TestCase):
    def test_colored_foam_balls(self):
        with tempfile.TemporaryDirectory() as root:
            for number, color in enumerate((RED, ORANGE_RED, ORANGE)):
                with self.subTest(color=color):
                    result = measure(make_shot(root, number, 1.1, ball=color), "hinten")
                    self.assertTrue(result["ball_farbig"])
                    self.assertLess(np.hypot(result["ball"][0] - BALL[0], result["ball"][1] - BALL[1]), 2)
                    self.assertLessEqual(abs(result["treffer_bild"] - IMPACT), 1)
                    self.assertGreater(result["ballflug"]["v"][0], 1.5)
                    self.assertGreaterEqual(len(result["kopf"]), 3)

    def test_live_check_counts_all_balls(self):
        image = np.full((640, 360, 3), (32, 47, 43), np.uint8)
        for y, color in zip((340, 364, 384, 410), ((251, 173, 190), ORANGE_RED, RED, ORANGE)):
            cv2.circle(image, (58, y), 5, color, -1)
        self.assertEqual(live_check(cv2.imencode(".jpg", image)[1].tobytes())[2], (1, 3))
        empty = np.full((640, 360, 3), (32, 47, 43), np.uint8)
        cv2.rectangle(empty, (190, 180), (360, 500), (20, 60, 110), -1)  # Holzwand
        self.assertEqual(live_check(cv2.imencode(".jpg", empty)[1].tobytes())[2], (0, 0))

    def test_measure_correct_and_learn(self):
        steps = [0.8, 0.95, 1.1, 1.25, 1.4, 1.55, 1.7, 1.85]
        with tempfile.TemporaryDirectory() as root:
            folders = [make_shot(root, i, step) for i, step in enumerate(steps)]
            first = measure(folders[0], "hinten")
            self.assertLessEqual(abs(first["treffer_bild"] - IMPACT), 1)
            self.assertLess(np.hypot(first["ball"][0] - BALL[0], first["ball"][1] - BALL[1]), 2)
            self.assertGreater(first["ballflug"]["v"][0], 1.5)
            self.assertLess(first["ballflug"]["v"][1], 0)
            self.assertIsNotNone(current_measurement(folders[0], "hinten"))

            for folder, step in list(zip(folders, steps))[1:]:
                measure(folder, "hinten")
                if folder is not folders[-1]:
                    mark_heads(folder, step)
            mark_heads(folders[0], steps[0])
            model = ShotModel(root)
            entry = model.train()["hinten"]
            self.assertEqual(entry["gelernt_aus"], len(folders) - 1)

            # Der letzte Schlag war beim Lernen der Kopf-Erkennung nicht dabei
            result = read_json(folders[-1] / "messung-hinten.json")
            ball, diam = result["ball"][:2], result["ball"][2]
            for k in (-3, -2, -1):
                head = result["kopf"][str(k)]
                self.assertEqual(head["quelle"], "modell")
                truth = to_rel(head_at(result["treffer_bild"] + k, steps[-1]), ball, diam)
                self.assertLess(np.hypot(head["x"] - truth[0], head["y"] - truth[1]), 0.8)
            goal = entry["ziele"]["club_speed"]
            self.assertLess(goal["fehler"], goal["fehler_durchschnitt"] / 2)
            self.assertEqual(goal["urteil"], "zu wenig Schläge")

            # Gespeichertes Modell liefert nach dem Neustart dieselben Werte
            again, shot = ShotModel(root), effective_shot(folders[-1])
            self.assertEqual(again.predict(shot, result), model.predict(shot, result))
            self.assertIn("club_speed", again.predict(shot, result))

            # Ausgeschlossene Schlaege und Misshits zaehlen nicht mit
            update_annotation(folders[0], training=False)
            update_annotation(folders[1], outcome="misshit", club="I7")
            self.assertEqual(model.train()["hinten"]["ziele"]["club_speed"]["anzahl"], len(folders) - 2)

    def test_manual_marks_win(self):
        with tempfile.TemporaryDirectory() as root:
            folder = make_shot(root, 1, 1.2)
            impact = measure(folder, "hinten")["treffer_bild"]
            write_json(folder / "marken-hinten.json", {
                "treffer": impact - 2, "ball": [140.0, 250.0, 13.0], "kopf": {str(impact - 3): [100.0, 200.0], str(impact - 4): None}})
            result = measure(folder, "hinten")
            self.assertEqual(result["treffer_bild"], impact - 2)
            self.assertEqual(result["ball"], [140.0, 250.0, 13.0])
            self.assertEqual(result["kopf"]["-1"]["quelle"], "hand")
            self.assertNotIn("-2", result["kopf"])

    def test_no_impact_is_reported(self):
        with tempfile.TemporaryDirectory() as root:
            result = measure(make_shot(root, 1, 1.2, impact=False), "hinten")
            self.assertEqual(result["hinweis"], "Treffmoment nicht gefunden")
            self.assertEqual(ShotModel(root).predict(effective_shot(Path(root) / f"r10-{1:032x}"), result), {})

    def test_noise_is_not_called_useful(self):
        noise = np.random.default_rng(4)
        x, y = noise.normal(size=(40, 6)), noise.normal(70, 4, 40)
        _, _, _, predicted = fit_target(x, y)
        average = (y.sum() - y) / (len(y) - 1)
        skill = 1 - ((predicted - y) ** 2).sum() / ((average - y) ** 2).sum()
        self.assertEqual(verdict(len(y), skill), "noch nicht brauchbar")


class FirstStartTest(unittest.TestCase):
    def test_shots_move_to_the_new_version(self):
        for place in ("appdata", ".", "appdata/appdata"):
            with tempfile.TemporaryDirectory() as old, tempfile.TemporaryDirectory() as new:
                shot = Path(old, place, "phone-shots", "r10-1")
                shot.mkdir(parents=True)
                (shot / "hinten.mp4").write_bytes(b"clip")
                Path(old, place, "settings.json").write_text("{}")
                self.assertIn("Handyschläge", uebernehme(old, new))
                self.assertEqual(Path(new, "appdata/phone-shots/r10-1/hinten.mp4").read_bytes(), b"clip")
                self.assertTrue((shot / "hinten.mp4").is_file())


if __name__ == "__main__":
    unittest.main()
