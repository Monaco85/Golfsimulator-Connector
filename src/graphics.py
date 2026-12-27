"""3D-Grafik der Driving Range: Sperre von Chromium aufheben und bei Fehlern die Grafikkarte nennen."""
import os
import sys

FLAGS = "QTWEBENGINE_CHROMIUM_FLAGS"
ALLOW = "--ignore-gpu-blocklist"


def allow_webgl():
    """Muss vor der QApplication laufen.

    Chromium sperrt WebGL2 auf manchen Grafikkarten und Treibern und in der Ersatzgrafik von Windows, etwa bei
    Fernsteuerung oder ohne Grafiktreiber. Dort läuft es trotzdem, in der Ersatzgrafik nur langsamer."""
    flags = os.environ.get(FLAGS, "")
    if ALLOW not in flags.split():
        os.environ[FLAGS] = f"{flags} {ALLOW}".strip()


def describe():
    """Aktive Grafikkarten und ob der PC ferngesteuert wird, für die Fehlermeldung."""
    if sys.platform != "win32":
        return "unbekannt"
    import win32api
    import win32con
    names, index = [], 0
    while True:
        try:
            device = win32api.EnumDisplayDevices(None, index)
        except win32api.error:
            break
        if not device.DeviceName:
            break
        if device.StateFlags & win32con.DISPLAY_DEVICE_ATTACHED_TO_DESKTOP and device.DeviceString not in names:
            names.append(device.DeviceString)
        index += 1
    remote = win32api.GetSystemMetrics(0x1000)  # SM_REMOTESESSION, fehlt in win32con
    return (", ".join(names) or "keine gefunden") + (" (Remotedesktop)" if remote else "")
