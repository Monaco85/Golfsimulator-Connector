"""Updates aus den GitHub-Releases: suchen, laden, prüfen und einspielen.

Ein laufendes Programm kann sich unter Windows nicht selbst ersetzen. Deshalb liegt die neue Fassung zuerst in
`_update` neben dem Programm und wird von dort mit `--update-einspielen` gestartet. Sie wartet, bis das alte Programm
beendet ist, tauscht die Programmdateien aus und startet das Programm wieder. Einstellungen, Schläge und die
Putt-Kamera (KEEP) werden nie angefasst. Geht beim Tauschen etwas schief, kommt die alte Fassung zurück.
"""
import ctypes
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread

import requests
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QProgressDialog

REPO = "Monaco85/Golfsimulator-Connector"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
FOLDER = "TheClubconnector"
EXE = "TheClubconnector.exe"
BUILD_FILE = "build.txt"
STAGING = "_update"
INSTALL = "--update-einspielen"
KEEP = {"appdata", "config.ini", "ball_tracking.exe", "error.png", STAGING}
_staging_lock = Lock()


class UpdateError(Exception):
    """Fehler mit einem Text, den man direkt anzeigen kann."""


class Cancelled(Exception):
    pass


@dataclass
class Release:
    build: int
    url: str
    size: int
    sha256: str


def program_folder():
    """Ordner des gebauten Programms oder None, wenn es aus dem Quellcode läuft."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else None


def current_build(folder):
    try:
        return int(Path(folder, BUILD_FILE).read_text(encoding="utf-8-sig").strip())
    except (OSError, ValueError):
        return 0


def newest(releases):
    """Neuester vollständiger Connector-Build. Releases der Kamera-App und unfertige Uploads zählen nicht."""
    found = []
    for release in releases:
        match = re.fullmatch(r"clubconnector-build-(\d+)", release.get("tag_name") or "")
        if not match or release.get("draft"):
            continue
        for asset in release.get("assets", []):
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
            url = asset.get("browser_download_url", "")
            if asset.get("name") == f"TheClubconnector-Windows-{match[1]}.zip" and digest and url.startswith(DOWNLOADS):
                found.append(Release(int(match[1]), url, int(asset["size"]), digest[1]))
    return max(found, key=lambda release: release.build, default=None)


def find_newest():
    try:
        answer = requests.get(RELEASES, timeout=15, headers={"Accept": "application/vnd.github+json",
                                                             "User-Agent": "TheClubconnector"})
        answer.raise_for_status()
        return newest(answer.json())
    except (requests.RequestException, ValueError) as error:
        logging.warning(f"Update-Suche: {error}")
        raise UpdateError("GitHub ist gerade nicht erreichbar. Prüfe die Internetverbindung und versuche es später noch einmal.")


def remove_staging(folder, tries=1, stop=lambda: False):
    """Räumt die Reste eines Updates weg. Direkt nach dem Update kann die neue Fassung dort noch kurz laufen."""
    staging = Path(folder, STAGING)
    for _ in range(tries):
        with _staging_lock:
            if stop():  # inzwischen lädt schon das nächste Update dorthin
                return False
            shutil.rmtree(staging, ignore_errors=True)
        if not staging.exists():
            return True
        time.sleep(1)
    return False


def download(release, folder, progress=lambda percent: None, cancelled=lambda: False):
    """Lädt die ZIP nach `_update`, prüft sie und entpackt sie. Gibt die neue EXE zurück."""
    staging = Path(folder, STAGING)
    if not remove_staging(folder, 5):
        raise UpdateError(f"Der Ordner {staging} lässt sich nicht leeren. Starte den PC neu und versuche es noch einmal.")
    with _staging_lock:
        try:
            staging.mkdir()
            archive, digest, done = staging / "neu.zip", hashlib.sha256(), 0
            with requests.get(release.url, stream=True, timeout=30, headers={"User-Agent": "TheClubconnector"}) as answer:
                answer.raise_for_status()
                with open(archive, "wb") as file:
                    for block in answer.iter_content(1 << 18):
                        if cancelled():
                            raise Cancelled
                        done += len(block)
                        if done > release.size:
                            break
                        digest.update(block)
                        file.write(block)
                        progress(done * 100 // release.size)
            if done != release.size or digest.hexdigest() != release.sha256:
                raise UpdateError("Die geladene Datei ist unvollständig oder verändert. Es wurde nichts installiert.")
            with zipfile.ZipFile(archive) as content:
                for name in content.namelist():
                    if cancelled():
                        raise Cancelled
                    content.extract(name, staging)
            archive.unlink()
            exe = staging / FOLDER / EXE
            if not exe.is_file() or current_build(exe.parent) != release.build:
                raise UpdateError("In der geladenen Datei fehlt das Programm. Es wurde nichts installiert.")
            return exe
        except BaseException as error:
            shutil.rmtree(staging, ignore_errors=True)
            if isinstance(error, PermissionError):
                raise UpdateError(f"In {folder} darf nicht geschrieben werden. Verschiebe den Programmordner zum Beispiel "
                                  "auf den Desktop oder in die Dokumente.") from error
            if isinstance(error, (OSError, zipfile.BadZipFile)):  # auch requests-Fehler
                logging.warning(f"Update laden: {error}")
                raise UpdateError(f"Das Update konnte nicht geladen werden: {error}") from error
            raise


def start(exe, *arguments):
    """Startet eine andere Fassung des Programms, ohne dass sie Dateien dieser Fassung mitbenutzt."""
    own = getattr(sys, "_MEIPASS", None)
    environment = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if own:
        environment["PATH"] = os.pathsep.join(
            path for path in environment.get("PATH", "").split(os.pathsep)
            if not os.path.normcase(path).startswith(os.path.normcase(own)))
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # sonst erbt der neue Prozess unseren DLL-Ordner
    try:
        return subprocess.Popen([str(exe), *map(str, arguments)], cwd=Path(exe).parent, env=environment, close_fds=True)
    finally:
        if own:
            ctypes.windll.kernel32.SetDllDirectoryW(own)


def wait_for_exit(pid, seconds=60):
    synchronize, timed_out = 0x00100000, 0x102
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(synchronize, False, int(pid))
    if not handle:
        return True  # schon beendet
    try:
        return kernel.WaitForSingleObject(handle, int(seconds * 1000)) != timed_out
    finally:
        kernel.CloseHandle(handle)


def _retry(action, seconds):
    """Virenscanner halten Dateien nach dem Beenden manchmal noch kurz fest."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return action()
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def install(new, target, seconds=20):
    """Ersetzt die Programmdateien in target durch die aus new. Bei einem Fehler bleibt die alte Fassung."""
    new, target = Path(new), Path(target)
    backup = target / STAGING / "alt"
    backup.mkdir(parents=True, exist_ok=True)
    moved, copied = [], []
    try:
        for source in sorted(new.iterdir()):
            if source.name.lower() in KEEP:
                continue
            place = target / source.name
            if place.exists():
                _retry(lambda: place.rename(backup / source.name), seconds)
                moved.append(source.name)
            copied.append(source.name)
            if source.is_dir():
                shutil.copytree(source, place)
            else:
                shutil.copy2(source, place)
    except OSError:
        for name in copied:
            _retry(lambda: _remove(target / name), seconds)
        for name in moved:
            _retry(lambda: (backup / name).rename(target / name), seconds)
        raise


def run_installer(target, pid):
    """Läuft in der neuen Fassung, gestartet aus `_update`."""
    app = QApplication.instance() or QApplication(sys.argv)
    label = QLabel("The Clubconnector wird aktualisiert …\n\nDas Programm startet gleich von selbst.")
    label.setWindowTitle("The Clubconnector")
    label.setAlignment(Qt.AlignCenter)
    label.setFixedSize(420, 130)
    label.show()
    errors = []

    def work():
        try:
            if not wait_for_exit(pid):
                raise UpdateError("Das laufende Programm ließ sich nicht beenden. Schließe es und versuche es noch einmal.")
            install(Path(sys.executable).parent, target)
        except Exception as error:
            errors.append(error)

    thread = Thread(target=work)
    thread.start()
    while thread.is_alive():
        app.processEvents()
        time.sleep(0.02)
    label.close()
    if errors:
        QMessageBox.warning(None, "Update", f"Das Update hat nicht geklappt, deine bisherige Fassung bleibt.\n\n{errors[0]}")
        if isinstance(errors[0], UpdateError):  # das alte Programm läuft noch
            return
    start(Path(target, EXE))


class Updater(QObject):
    """Knopf „Update“ im Hauptfenster."""
    checked = Signal(object, object)
    progress = Signal(int)
    downloaded = Signal(object, object)

    def __init__(self, window, action):
        super().__init__(window)
        self.window, self.action = window, action
        self.folder = program_folder()
        self.cancel, self.loading = Event(), Event()
        self.dialog = None
        action.triggered.connect(self.check)
        self.checked.connect(self.__checked)
        self.downloaded.connect(self.__downloaded)
        if self.folder and Path(self.folder, STAGING).exists():
            Thread(target=remove_staging, args=(self.folder, 30, self.loading.is_set), daemon=True).start()

    def __message(self, text):
        self.action.setEnabled(True)
        QMessageBox.information(self.window, "Update", text)

    def check(self):
        self.action.setEnabled(False)
        self.window.statusBar().showMessage("Suche nach Updates …", 5000)

        def run():
            try:
                result = find_newest(), None
            except Exception as error:
                result = None, error
            self.checked.emit(*result)
        Thread(target=run, daemon=True).start()

    def __checked(self, release, error):
        if error:
            return self.__message(str(error))
        if release is None:
            return self.__message("Auf GitHub liegt gerade kein passender Build.")
        if not self.folder:
            return self.__message(f"Auf GitHub liegt Build {release.build}.\n\nDieses Programm läuft aus dem Quellcode. "
                                  "Aktualisieren geht nur im fertigen Windows-Programm.")
        build = current_build(self.folder)
        if release.build <= build:
            return self.__message(f"Du hast die neueste Fassung (Build {build}).")
        answer = QMessageBox.question(
            self.window, "Update", f"Build {release.build} ist da, du hast " + (f"Build {build}" if build else "einen älteren Stand") +
            f".\n\nJetzt laden ({release.size / 1e6:.0f} MB) und installieren? Das Programm startet danach neu. "
            "Einstellungen, Schläge und Videos bleiben.")
        if answer != QMessageBox.StandardButton.Yes:
            self.action.setEnabled(True)
            return
        self.__download(release)

    def __download(self, release):
        self.cancel.clear()
        self.loading.set()
        self.dialog = QProgressDialog(f"Build {release.build} wird geladen …", "Abbrechen", 0, 100, self.window)
        self.dialog.setWindowTitle("Update")
        self.dialog.setWindowModality(Qt.WindowModal)
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.setMinimumDuration(0)
        self.dialog.canceled.connect(self.cancel.set)
        self.progress.connect(self.dialog.setValue)
        self.dialog.show()
        last = [-1]

        def progress(percent):
            if percent != last[0]:
                last[0] = percent
                self.progress.emit(percent)

        def run():
            try:
                result = download(release, self.folder, progress, self.cancel.is_set), None
            except Exception as error:
                result = None, error
            self.downloaded.emit(*result)
        Thread(target=run, daemon=True).start()

    def __downloaded(self, exe, error):
        self.progress.disconnect(self.dialog.setValue)
        self.dialog.canceled.disconnect(self.cancel.set)
        self.dialog.close()
        self.dialog.deleteLater()
        self.dialog = None
        if isinstance(error, Cancelled) or self.cancel.is_set():
            self.action.setEnabled(True)
            return
        if error:
            return self.__message(str(error))
        try:
            start(exe, INSTALL, self.folder, os.getpid())
        except OSError as problem:
            return self.__message(f"Das Update ließ sich nicht starten: {problem}")
        QApplication.closeAllWindows()  # auch offene Hinweise, sonst endet das Programm nicht

    def shutdown(self):
        self.cancel.set()
