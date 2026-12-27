"""Rohdaten des Golfsensors: jeden Schwung als CSV ablegen und alles zur Fehlersuche in eine ZIP packen."""
import json
import re
import struct
import zipfile
from datetime import datetime
from pathlib import Path

FOLDER = "sensor-rohdaten"
KEEP = 60           # so viele Schwünge bleiben liegen, etwa 11 MB
SAMPLE = 14         # Byte je Probe: µs seit der vorigen, dann ax ay az gx gy gz, wie in golfsensor/nachricht.h
OWN = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(-\d+)?_(schlag|ohne)\.csv")


def save_raw(folder, raw, now=None):
    """Schreibt einen Schwung und räumt die ältesten weg. Gibt die Datei zurück."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    kind = "schlag" if raw["kind"] == "schlag" else "ohne"
    name = f"{now or datetime.now():%Y-%m-%d_%H-%M-%S}"
    path, extra = folder / f"{name}_{kind}.csv", 1
    while path.exists():
        extra += 1
        path = folder / f"{name}-{extra}_{kind}.csv"
    us, rows = 0, [f"# {json.dumps(raw['details'])}"] if raw.get("details") else []  # liest leseAngaben in range/Schwung-3D.html
    rows += ["us,ax_g,ay_g,az_g,gx_grad_s,gy_grad_s,gz_grad_s"]
    for step, *values in struct.iter_unpack("<H6h", raw["data"]):
        us += step
        rows.append(f"{us}," + ",".join([f"{v * raw['acc']:.3f}" for v in values[:3]] + [f"{v * raw['gyro']:.1f}" for v in values[3:]]))
    path.write_text("\n".join(rows) + "\n", encoding="ascii")
    for old in sorted((p for p in folder.iterdir() if OWN.fullmatch(p.name)), key=lambda p: p.name)[:-KEEP]:
        old.unlink(missing_ok=True)
    return path


def pack(shots, target):
    """Schlagliste, Rohdaten und die Protokollzeilen des Golfsensors. Einstellungen und alles andere bleiben draußen."""
    shots = Path(shots)
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        if shots.is_file():
            archive.write(shots, shots.name)
        raw = shots.parent / FOLDER
        for path in sorted(p for p in raw.iterdir() if OWN.fullmatch(p.name)) if raw.is_dir() else ():
            archive.write(path, f"{FOLDER}/{path.name}")
            count += 1
        lines = []
        logs = shots.parent / "logs"
        for log in sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime) if logs.is_dir() else ():
            lines += [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if "Golfsensor: " in line]
        archive.writestr("golfsensor.log", "\n".join(lines[-3000:]))
    return count
