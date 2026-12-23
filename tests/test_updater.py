"""Updater: Auswahl des Builds, Prüfung der Datei, Tausch ohne Verlust der Einstellungen, Knopf im Fenster."""
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from src import updater
from src.updater import DOWNLOADS, EXE, FOLDER, STAGING, Cancelled, Release, UpdateError, Updater


def listed(build, name=None, tag=None, digest="sha256:" + "a" * 64, url=None, **values):
    name = name or f"TheClubconnector-Windows-{build}.zip"
    tag = tag or f"clubconnector-build-{build}"
    return {"tag_name": tag, "draft": False, "prerelease": True, **values, "assets": [
        {"name": name, "size": 5, "digest": digest, "browser_download_url": url or f"{DOWNLOADS}{tag}/{name}"}]}


def archive(build):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as content:
        for name, text in {EXE: f"exe {build}", "build.txt": f"{build}\r\n", "_internal/neu.dll": "neu",
                           "Lizenzen/a.txt": "neu", "appdata/settings.json": "fremd"}.items():
            content.writestr(f"{FOLDER}/{name}", text)
    return data.getvalue()


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name, "Mein Connector")
        for name, text in {EXE: "exe 20", "build.txt": "20", "_internal/alt.dll": "alt", "appdata/settings.json": "meine",
                           "appdata/phone-shots/1/video.mp4": "video", "config.ini": "putt", "ball_tracking.exe": "kamera",
                           "notiz.txt": "eigene Datei"}.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def files(self):
        return {str(path.relative_to(self.folder)).replace("\\", "/"): path.read_text()
                for path in self.folder.rglob("*") if path.is_file()}

    def serve(self, data):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/neu.zip"

    def release(self, data, build=21, **values):
        return Release(**{"build": build, "url": self.serve(data), "size": len(data),
                          "sha256": hashlib.sha256(data).hexdigest(), **values})

    def test_only_complete_connector_builds_count(self):
        good = listed(21)
        self.assertEqual(updater.newest([
            listed(9), good, listed(100, tag="connector-camera-v100"), listed(30, tag="handy-connector-v1-30"),
            listed(31, draft=True), listed(32, digest=None), listed(33, url="https://example.com/x.zip"),
            listed(34, name="Quellcode.zip"), {"tag_name": "clubconnector-build-35"}]).build, 21)
        self.assertIsNone(updater.newest([]))

    def test_update_keeps_everything_that_belongs_to_the_player(self):
        before, seen = self.files(), []
        exe = updater.download(self.release(archive(21)), self.folder, seen.append)
        self.assertEqual((exe, seen[-1]), (self.folder / STAGING / FOLDER / EXE, 100))
        updater.install(exe.parent, self.folder)
        self.assertTrue(updater.remove_staging(self.folder))
        after = self.files()
        for name in ("appdata/settings.json", "appdata/phone-shots/1/video.mp4", "config.ini", "ball_tracking.exe", "notiz.txt"):
            self.assertEqual(after[name], before[name])
        self.assertEqual((after[EXE], updater.current_build(self.folder), after["_internal/neu.dll"]), ("exe 21", 21, "neu"))
        self.assertNotIn("_internal/alt.dll", after)

    def test_damaged_or_wrong_files_change_nothing(self):
        before, data = self.files(), archive(21)
        for release in (self.release(data, sha256="0" * 64), self.release(data, size=len(data) + 1),
                        self.release(data, size=len(data) - 1), self.release(data, build=22), self.release(b"kein zip")):
            with self.assertRaises(UpdateError):
                updater.download(release, self.folder)
            self.assertEqual(self.files(), before)
        with self.assertRaises(Cancelled):
            updater.download(self.release(data), self.folder, cancelled=lambda: True)
        self.assertEqual(self.files(), before)

    def test_failed_swap_restores_the_old_version(self):
        before = self.files()
        exe = updater.download(self.release(archive(21)), self.folder)
        with patch("src.updater.shutil.copytree", side_effect=OSError("Platte voll")), self.assertRaises(OSError):
            updater.install(exe.parent, self.folder, seconds=0)
        # Eine noch benutzte Datei blockiert den Tausch ebenfalls
        with open(self.folder / "_internal" / "alt.dll"), self.assertRaises(OSError):
            updater.install(exe.parent, self.folder, seconds=0)
        updater.remove_staging(self.folder)
        self.assertEqual(self.files(), before)

    def test_cleanup_leaves_the_next_update_alone(self):
        staging = self.folder / STAGING
        staging.mkdir()
        (staging / "neu.zip").write_text("x")
        self.assertFalse(updater.remove_staging(self.folder, 3, stop=lambda: True))
        self.assertTrue((staging / "neu.zip").exists())
        self.assertTrue(updater.remove_staging(self.folder))

    def test_waits_for_the_running_program(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
        self.assertFalse(updater.wait_for_exit(process.pid, 0.2))
        self.assertTrue(updater.wait_for_exit(process.pid, 20))
        process.wait()

    def click(self, release, folder, answer=QMessageBox.StandardButton.Yes):
        """Drückt „Update“ und gibt die gezeigten Texte und den Start der neuen Fassung zurück."""
        window, texts = QMainWindow(), []
        action = QAction("Update", window)
        window.show()

        def question(parent, title, text):
            texts.append(text)
            return answer
        found = {"side_effect": release} if isinstance(release, Exception) else {"return_value": release}
        with patch("src.updater.program_folder", return_value=folder), patch("src.updater.find_newest", **found), \
                patch("src.updater.QMessageBox.question", question), patch("src.updater.start") as start, \
                patch("src.updater.QMessageBox.information", lambda parent, title, text: texts.append(text)):
            Updater(window, action)
            action.trigger()
            self.assertFalse(action.isEnabled())
            deadline = time.monotonic() + 10
            while not action.isEnabled() and window.isVisible() and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
        self.assertTrue(action.isEnabled() or not window.isVisible())
        visible = window.isVisible()
        window.close()
        return texts, start, visible

    def test_button(self):
        release = self.release(archive(21))
        texts, start, visible = self.click(release, self.folder)
        self.assertIn("Build 21 ist da, du hast Build 20", texts[0])
        self.assertEqual((start.call_args[0], visible),
                         ((self.folder / STAGING / FOLDER / EXE, updater.INSTALL, self.folder, os.getpid()), False))
        updater.remove_staging(self.folder)
        for args, text in ((((release, self.folder, QMessageBox.StandardButton.No)), "Build 21 ist da"),
                           ((Release(20, "", 1, ""), self.folder), "neueste Fassung (Build 20)"),
                           ((None, self.folder), "kein passender Build"), ((release, None), "aus dem Quellcode"),
                           ((UpdateError("nicht erreichbar"), self.folder), "nicht erreichbar"),
                           ((self.release(b"kaputt"), self.folder), "konnte nicht geladen werden")):
            texts, start, visible = self.click(*args)
            self.assertIn(text, texts[-1])
            self.assertEqual((start.called, visible), (False, True))


if __name__ == "__main__":
    unittest.main()
