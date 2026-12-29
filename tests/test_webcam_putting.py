"""Webcam-Putten: nachgestellte Putts, Standardwerte, Start und Ende des Kameraprozesses."""
import math
import os
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
FPS, RADIUS, START = 90, 14, (200, 250)
MM_PER_PIXEL = 21.33 / RADIUS
CONFIG = """[putting]
startx1 = 144
startx2 = 251
y1 = 154
y2 = 345
radius = 14
mjpeg = 1
fps = 90
height = 0
width = 0
customhsv = {'hmin': 1, 'smin': 231, 'vmin': 178, 'hmax': 26, 'smax': 254, 'vmax': 255}
"""


def ball_color(low=(1, 231, 178), high=(26, 254, 255)):
    """Farbe mitten im eingestellten Bereich. ball_tracking wandelt das Bild zweimal nach HSV um."""
    steps = np.arange(0, 256, 5, np.uint8)
    colors = np.stack(np.meshgrid(steps, steps, steps), -1).reshape(-1, 1, 3)
    twice = cv2.cvtColor(cv2.cvtColor(colors, cv2.COLOR_BGR2HSV), cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(int)
    room = np.minimum(twice - low, np.array(high) - twice).min(1)
    return tuple(int(v) for v in colors[room.argmax(), 0])


def putts(shots):
    """Bilder zu [(mph, Grad)]: Ball liegt, rollt aus dem Bild, dann kurze Pause."""
    color = ball_color()
    noise = np.random.default_rng(1).integers(90, 100, (360, 640, 3), np.uint8)
    for mph, angle in shots:
        speed = mph * 447.04 / MM_PER_PIXEL / FPS
        way = [0] * 60 + [speed * i for i in range(1, int(480 / speed))]
        for step in way + [None] * 90:
            frame = noise.copy()
            if step is not None:
                x, y = START[0] + step * math.cos(math.radians(angle)), START[1] + step * math.sin(math.radians(angle))
                cv2.circle(frame, (int(x * 16), int(y * 16)), RADIUS * 16, color, -1, cv2.LINE_AA, 4)
            yield frame


def track(shots, run, arguments=("-c", "red", "-w", "0", "-r", "320")):
    """Lässt ball_tracking über die Bilder laufen und gibt die gemeldeten Putts zurück."""
    clock, sent, writers = [1000.0], [], []

    class Camera:
        def __init__(self, *_):
            self.frames = putts(shots)

        def read(self):
            clock[0] += 1 / FPS
            frame = next(self.frames, None)
            return frame is not None, frame

        def get(self, prop):
            return {cv2.CAP_PROP_FRAME_WIDTH: 640.0, cv2.CAP_PROP_FRAME_HEIGHT: 360.0, cv2.CAP_PROP_FPS: 90.0}.get(prop, 1.0)

        def set(self, *_):
            return True

        def release(self):
            pass

    def writer(name, *_, **__):
        writers.append(name)
        return Mock()

    def post(url, json):
        sent.append((float(json["ballData"]["BallSpeed"]), float(json["ballData"]["LaunchDirection"])))
        return Mock(json=lambda: {"result": "Success"})

    with patch("cv2.VideoCapture", Camera), patch("cv2.VideoWriter", writer), patch("cv2.imshow"), \
            patch("cv2.waitKey", return_value=0), patch("cv2.destroyAllWindows"), patch("time.sleep"), \
            patch("time.time", lambda: clock[0]), patch("requests.post", post), \
            patch("sys.argv", ["ball_tracking", *arguments]), patch("builtins.print"):
        run()
    return sent, writers


class TrackingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)

    def run_module(self):
        runpy.run_module("src.webcam_putting.ball_tracking")

    def test_putts_are_measured(self):
        Path("config.ini").write_text(CONFIG)
        shots = [(3, 0), (8, 3), (5, -4)]
        sent, writers = track(shots, self.run_module)
        self.assertEqual(len(sent), len(shots))
        for (mph, angle), (speed, direction) in zip(shots, sent):
            self.assertAlmostEqual(speed, mph, delta=0.1)
            self.assertAlmostEqual(direction, angle, delta=0.3)
        self.assertNotIn("Calibration.mp4", writers)

    def test_missing_config_gets_defaults(self):
        track([], self.run_module)
        self.assertIn("startx2 = 180", Path("config.ini").read_text())

    def test_calibration_still_records(self):
        self.assertIn("Calibration.mp4", track([], self.run_module, ("-c", "calibrate"))[1])


class ProcessTest(unittest.TestCase):
    def device(self, **webcam):
        from src.device_putting_webcam import DevicePuttingWebcam
        settings = {"auto_start": "Yes", "ball_color": "red", "camera": 0, "width": "320", "params": "-b 32",
                    "window_name": "gibt es nicht", **webcam}
        device = DevicePuttingWebcam.__new__(DevicePuttingWebcam)
        device.__dict__.update(main_window=SimpleNamespace(putting_settings=SimpleNamespace(webcam=settings)), _process=None,
                               device_worker=None, device_thread=None)
        return device

    def test_starts_once_with_settings_and_ends_with_the_connector(self):
        device = self.device()
        with patch("src.device_putting_webcam.subprocess.Popen") as popen:
            process = popen.return_value
            process.poll.return_value = None
            device.start_app()
            device.start_app()
            popen.assert_called_once()
            self.assertEqual(popen.call_args[0][0][-10:],
                             ["--putt-kamera", str(os.getpid()), "-c", "red", "-w", "0", "-r", "320", "-b", "32"])
            device.shutdown()
            process.terminate.assert_called_once()

    def test_auto_start_off(self):
        with patch("src.device_putting_webcam.subprocess.Popen") as popen:
            self.device(auto_start="No").start_app()
            popen.assert_not_called()

    def test_camera_ends_when_the_connector_is_gone(self):
        connector = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(connector.stdin.close)
        camera = subprocess.Popen([sys.executable, "-c", "import sys, time; from src.webcam_putting import _exit_with; "
                                   "from threading import Thread; Thread(target=_exit_with, args=(int(sys.argv[1]),), daemon=True).start(); "
                                   "time.sleep(30)", str(connector.pid)], cwd=Path(__file__).resolve().parents[1])
        self.addCleanup(camera.kill)
        time.sleep(1.5)
        self.assertIsNone(camera.poll())
        connector.kill()
        self.assertEqual(camera.wait(10), 0)


if __name__ == "__main__":
    unittest.main()
