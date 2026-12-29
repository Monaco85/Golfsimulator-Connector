"""Legt die Lizenztexte aller mitgelieferten fremden Bestandteile in einen Ordner. Läuft beim Bauen der Windows-ZIP.

Aufruf: python tools/lizenzen.py <Zielordner>
"""
import shutil
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Paket: (Lizenz, Quelle)
PACKAGES = {
    "PySide6": ("LGPL-3.0", "https://code.qt.io/cgit/pyside/pyside-setup.git"),
    "PySide6_Essentials": ("LGPL-3.0, enthält Qt", "https://download.qt.io/official_releases/qt/"),
    "PySide6_Addons": ("LGPL-3.0, enthält Qt", "https://download.qt.io/official_releases/qt/"),
    "shiboken6": ("LGPL-3.0", "https://code.qt.io/cgit/pyside/pyside-setup.git"),
    "numpy": ("BSD-3-Clause", "https://github.com/numpy/numpy"),
    "opencv-python": ("Apache-2.0, enthält FFmpeg (LGPL-2.1)", "https://github.com/opencv/opencv-python"),
    "pillow": ("MIT-CMU", "https://github.com/python-pillow/Pillow"),
    "tesserocr": ("MIT, enthält Tesseract (Apache-2.0) und Leptonica (BSD-2-Clause)", "https://github.com/sirfz/tesserocr"),
    "protobuf": ("BSD-3-Clause", "https://github.com/protocolbuffers/protobuf"),
    "pycryptodome": ("BSD-2-Clause und Public Domain", "https://github.com/Legrandin/pycryptodome"),
    "pyqtgraph": ("MIT", "https://github.com/pyqtgraph/pyqtgraph"),
    "pywin32": ("PSF-2.0", "https://github.com/mhammond/pywin32"),
    "requests": ("Apache-2.0", "https://github.com/psf/requests"),
    "urllib3": ("MIT", "https://github.com/urllib3/urllib3"),
    "certifi": ("MPL-2.0", "https://github.com/certifi/python-certifi"),
    "charset-normalizer": ("MIT", "https://github.com/jawah/charset_normalizer"),
    "idna": ("BSD-3-Clause", "https://github.com/kjd/idna"),
    "cobs": ("MIT", "https://github.com/cmcqueen/cobs-python"),
    "crcmod": ("MIT", "https://crcmod.sourceforge.net/"),
    "setuptools": ("MIT", "https://github.com/pypa/setuptools"),
    "packaging": ("Apache-2.0 oder BSD-2-Clause", "https://github.com/pypa/packaging"),
    "pyinstaller": ("GPL-2.0-or-later mit Ausnahme für gebaute Programme", "https://github.com/pyinstaller/pyinstaller"),
}
# Quellcode anderer, der im Connector steckt
SOURCES = {
    "Webcam-Putten: cam-putting-py 1.6 (Commit 805ab75) von alleexx": ("GPL-3.0", "https://github.com/alleexx/cam-putting-py", "GPL-3.0.txt"),
    "Webcam-Putten: Color Module von cvzone": ("MIT", "https://github.com/cvzone/cvzone", "cvzone.txt"),
}
# Fremde Teile in firmware/golfsensor.ino.bin
FIRMWARE = {
    "Golfsensor: Arduino-Kern für ESP32 3.3.6": ("LGPL-2.1-or-later", "https://github.com/espressif/arduino-esp32", "LGPL-3.0.txt, GPL-3.0.txt"),
    "Golfsensor: BLE-Bibliothek, ESP-IDF 5.5, NimBLE, Mbed TLS": ("Apache-2.0", "https://github.com/espressif/esp-idf", "Apache-2.0.txt"),
    "Golfsensor: FreeRTOS, Newlib, GCC-Laufzeit": ("MIT, BSD, GPL-3.0 mit Ausnahme", "https://github.com/espressif/esp-idf", "ESP32-Firmware.txt"),
}
# Diese Pakete liefern den Text ihrer freien Lizenz nicht mit
LGPL = {"PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6"}


def license_files(package):
    for file in metadata.distribution(package).files or []:
        top = file.parts[0].endswith(".dist-info") or len(file.parts) == 2
        if top and any(word in file.name.lower() for word in ("licen", "copying", "notice")):
            yield Path(metadata.distribution(package).locate_file(file))


def collect(target):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    python = Path(sys.base_prefix, "LICENSE.txt")
    shutil.copy2(python, target / "Python.txt")
    shutil.copy2(ROOT / "licenses" / "LGPL-3.0.txt", target / "LGPL-3.0.txt")
    shutil.copy2(ROOT / "LICENSE", target / "GPL-3.0.txt")
    shutil.copy2(ROOT / "licenses" / "ESP32-Firmware.txt", target / "ESP32-Firmware.txt")
    shutil.copy2(ROOT / "licenses" / "cvzone.txt", target / "cvzone.txt")
    shutil.copy2(next(license_files("requests")), target / "Apache-2.0.txt")
    rows = [f"| Python {sys.version.split()[0]} | PSF-2.0 | https://www.python.org | Python.txt |"]
    for package, (name, source) in PACKAGES.items():
        if package in LGPL:
            texts = ["LGPL-3.0.txt", "GPL-3.0.txt"]
        else:
            texts = []
            for file in license_files(package):
                copy = f"{package}-{file.name}" if file.suffix else f"{package}-{file.name}.txt"
                shutil.copy2(file, target / copy)
                texts.append(copy)
            if not texts:
                raise SystemExit(f"Kein Lizenztext gefunden: {package}")
        rows.append(f"| {package} {metadata.version(package)} | {name} | {source} | {', '.join(texts)} |")
    rows += [f"| {part} | {name} | {source} | {texts} |" for part, (name, source, texts) in {**SOURCES, **FIRMWARE}.items()]
    (target / "UEBERSICHT.md").write_text(
        "# Fremde Bestandteile von The Clubconnector\n\n"
        "The Clubconnector selbst steht unter der GPL-3.0. Die Golfsensor-Firmware im Ordner `firmware` ist ein eigenes Programm, siehe dort `LIESMICH.md`. Diese Bestandteile werden mitgeliefert:\n\n"
        "| Bestandteil | Lizenz | Quellcode | Text in diesem Ordner |\n|---|---|---|---|\n" + "\n".join(rows) +
        "\n\nQt und PySide6 liegen als einzelne Dateien im Ordner `_internal` und lassen sich dort durch eigene Fassungen ersetzen.\n"
        "Tesseract: https://github.com/tesseract-ocr/tesseract · Leptonica: https://github.com/DanBloomberg/leptonica · "
        "FFmpeg: https://ffmpeg.org\n", encoding="utf-8")
    return len(rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(f"{collect(sys.argv[1])} Bestandteile dokumentiert")
