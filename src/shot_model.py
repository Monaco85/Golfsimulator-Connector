"""Lernt aus Handy-Messungen und R10-Werten, die Schlagdaten vorherzusagen.

Zwei Teile, je Kamera (hinten/seitlich) getrennt:
1. Schlaegerkopf-Erkennung, gelernt aus korrigierten oder bestaetigten Schlaegen (club_tracking).
2. Rechenmodell vom Video zu den R10-Werten: Ridge-Regression mit wenigen Kennzahlen.

Die Genauigkeit wird immer an Schlaegen bestimmt, die beim Lernen nicht dabei waren
(leave-one-out), und mit "immer den Durchschnitt raten" verglichen. Gespeichert wird in
``handy-modell.json`` im Ordner der Schlaege.
"""
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from src.club_tracking import HeadDetector, to_rel
from src.phone_capture import CAMERAS, SHOT_ID, club_code
from src.shot_analysis import VERSION, current_measurement, load_windows, measure, read_json, remeasure, write_json

MODEL_NAME = "handy-modell.json"
MIN_TRAIN = 6
ALPHAS = (1.0, 3.0, 10.0, 30.0)
HEAD = ("kopf_vx", "kopf_vy", "kopf_v", "kopf_x12", "kopf_y12")
# Zielwert -> (Name, Einheit, Kennzahlen). Der Ball fliesst nur in die Abflugrichtungen ein, damit das
# Modell auch fuer Luftbaelle gilt.
TARGETS = {
    "club_speed": ("Schlägerkopf", "mph", HEAD),
    "speed": ("Ballgeschwindigkeit", "mph", HEAD),
    "vla": ("Abflugwinkel", "°", (*HEAD, "ball_dx", "ball_dy")),
    "hla": ("Startrichtung", "°", ("kopf_vx", "kopf_vy", "ball_dx", "ball_dy")),
    "path": ("Schwungbahn", "°", HEAD),
    "angle_of_attack": ("Eintreffwinkel", "°", HEAD),
    "face_to_target": ("Schlagfläche", "°", (*HEAD, "ball_dx", "ball_dy")),
    "total_spin": ("Spin", "rpm", HEAD),
}
LOFTS = {"DR": 10.5, "W3": 15, "W5": 18, "H4": 22, "H5": 25, "I3": 20, "I4": 22, "I5": 25, "I6": 28, "I7": 32,
         "I8": 36, "I9": 41, "PW": 45, "GW": 50, "AW": 50, "SW": 55, "LW": 60}


def number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def effective_shot(folder):
    """Schlagdaten samt den Korrekturen aus annotation.json."""
    folder = Path(folder)
    shot = read_json(folder / "shot.json", {})
    note = read_json(folder / "annotation.json", {})
    reference = shot.get("reference") if isinstance(shot.get("reference"), dict) else {}
    if not (number(reference.get("speed")) or 0) > 0:
        reference = {}
    return {
        "id": folder.name, "ordner": str(folder), "zeit": shot.get("received_at"),
        "schlaeger": club_code(note.get("club")) or club_code(shot.get("club")),
        "balltyp": note.get("ball_type") or shot.get("ball_type"), "quelle": shot.get("source"),
        "notiz": note.get("note") or "", "misshit": note.get("outcome") == "misshit",
        "training": note.get("training", True) is not False, "r10": reference,
        "kameras": [role for role in sorted(CAMERAS) if (folder / f"{role}.mp4").is_file()],
    }


def update_annotation(folder, **changes):
    path = Path(folder) / "annotation.json"
    note = read_json(path, {})
    note.update(changes, annotated_at=datetime.now().astimezone().isoformat(timespec="seconds"))
    write_json(path, note)
    return note


def shot_folders(root):
    root = Path(root)
    return sorted((f for f in root.iterdir() if f.is_dir() and SHOT_ID.fullmatch(f.name)),
                  key=lambda f: f.name) if root.is_dir() else []


def row_values(measurement, club, names):
    values = [number(measurement["merkmale"].get(name)) for name in names]
    if any(v is None for v in values):
        return None
    return [*values, float(LOFTS.get(club, 32))]


def solve(x, y, alpha):
    mean, scale = x.mean(0), x.std(0)
    used = scale > 1e-9
    z = np.where(used, (x - mean) / np.where(used, scale, 1), 0)
    weights = np.linalg.solve(z.T @ z + alpha * np.eye(z.shape[1]), z.T @ (y - y.mean()))
    slope = np.where(used, weights / np.where(used, scale, 1), 0)
    return slope, float(y.mean() - slope @ mean)


def leave_one_out(x, y, alpha):
    keep = ~np.eye(len(y), dtype=bool)
    out = []
    for i, k in enumerate(keep):
        slope, offset = solve(x[k], y[k], alpha)
        out.append(slope @ x[i] + offset)
    return np.array(out)


def best_alpha(x, y):
    return min(ALPHAS, key=lambda alpha: float(((leave_one_out(x, y, alpha) - y) ** 2).sum()))


def fit_target(x, y):
    """Modell und ehrliche Vorhersagen: Auch die Glaettung wird ohne den geprueften Schlag gewaehlt."""
    keep = ~np.eye(len(y), dtype=bool)
    predicted = []
    for i, k in enumerate(keep):
        slope, offset = solve(x[k], y[k], best_alpha(x[k], y[k]) if len(y) <= 60 else 10.0)
        predicted.append(slope @ x[i] + offset)
    alpha = best_alpha(x, y) if len(y) <= 400 else 10.0
    slope, offset = solve(x, y, alpha)
    return slope, offset, alpha, np.array(predicted)


def verdict(count, skill):
    if count < 15:
        return "zu wenig Schläge"
    return "brauchbar" if skill >= 0.5 else "Tendenz" if skill >= 0.2 else "noch nicht brauchbar"


class ShotModel:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / MODEL_NAME
        self.data = {}
        self.detectors = {}
        self.load()

    def load(self):
        data = read_json(self.path, {})
        if data.get("version") != VERSION:
            data = {}
        self.data = data
        self.detectors = {cam: HeadDetector.from_dict(entry.get("detektor"))
                          for cam, entry in data.get("kameras", {}).items()}

    def detector(self, cam):
        return self.detectors.get(cam)

    def info(self, cam):
        return self.data.get("kameras", {}).get(cam, {})

    def train(self, progress=lambda text: None):
        """Lernt aus allen Schlaegen neu. Rueckgabe: Zusammenfassung je Kamera."""
        entries, detectors = {}, {}
        folders = shot_folders(self.root)
        for cam in sorted(CAMERAS):
            shots = [(f, effective_shot(f)) for f in folders if (f / f"{cam}.mp4").is_file()]
            shots = [(f, s) for f, s in shots if s["training"]]
            if not shots:
                continue
            for i, (folder, _) in enumerate(shots):
                if current_measurement(folder, cam) is None:
                    progress(f"Kamera {cam}: Clip {i + 1} von {len(shots)} auswerten")
                    measure(folder, cam, self.detector(cam))
            progress(f"Kamera {cam}: Schlägerkopf-Erkennung lernen")
            detector, checked = self.fit_detector(cam, shots)
            detectors[cam] = detector
            rows = []
            for i, (folder, shot) in enumerate(shots):
                progress(f"Kamera {cam}: Schlag {i + 1} von {len(shots)}")
                measurement = remeasure(folder, cam, detector)
                if measurement and measurement.get("version") == VERSION and shot["r10"] \
                        and not shot["misshit"] and shot["balltyp"] == "original":
                    rows.append((folder.name, shot, measurement))
            entries[cam] = {"detektor": detector.to_dict(), "gelernt_aus": checked, "ziele": self.fit_targets(rows)}
        self.data = {"version": VERSION, "gelernt_am": datetime.now().astimezone().isoformat(timespec="seconds"),
                     "kameras": entries}
        self.detectors = detectors
        write_json(self.path, self.data)
        return entries

    @staticmethod
    def fit_detector(cam, shots):
        samples, used = [], 0
        for folder, _ in shots:
            marks = read_json(folder / f"marken-{cam}.json", {})
            measurement = current_measurement(folder, cam)
            if not marks.get("kopf") or not measurement or measurement.get("treffer_bild") is None:
                continue
            windows, count = load_windows(folder, cam), 0
            for frame, point in marks["kopf"].items():
                offset = int(frame) - measurement["treffer_bild"]
                if point and offset in windows:
                    samples.append((windows[offset], offset, to_rel(point, measurement["ball"][:2], measurement["ball"][2])))
                    count += 1
            used += count > 0
        detector = HeadDetector()
        detector.fit(samples, used)
        return detector, used

    @staticmethod
    def fit_targets(rows):
        targets = {}
        for key, (_, _, names) in TARGETS.items():
            usable = []
            for shot_id, shot, measurement in rows:
                x, y = row_values(measurement, shot["schlaeger"], names), number(shot["r10"].get(key))
                if x is not None and y is not None:
                    usable.append((shot_id, x, y, shot["schlaeger"]))
            if len(usable) < MIN_TRAIN:
                targets[key] = {"anzahl": len(usable)}
                continue
            x, y = np.array([u[1] for u in usable]), np.array([u[2] for u in usable])
            slope, offset, alpha, predicted = fit_target(x, y)
            n = len(y)
            average = (y.sum() - y) / (n - 1)
            error, plain = np.abs(predicted - y), np.abs(average - y)
            spread = float(((average - y) ** 2).sum())
            skill = 1 - float(((predicted - y) ** 2).sum()) / spread if spread > 1e-9 else 0.0
            targets[key] = {
                "anzahl": n, "schlaeger": dict(Counter(u[3] for u in usable if u[3])), "kennzahlen": list(names), "steigung": slope.tolist(), "versatz": offset, "alpha": alpha,
                "fehler": round(float(error.mean()), 3), "fehler_durchschnitt": round(float(plain.mean()), 3),
                "guete": round(skill, 3), "urteil": verdict(n, skill), "bereich": [float(y.min()), float(y.max())],
                "pruefung": [[u[0], round(u[2], 2), round(float(p), 2)] for u, p in zip(usable, predicted)],
            }
        return targets

    def predict(self, shot, measurement):
        """{Zielwert: Vorhersage}. War der Schlag im Training, kommt der Pruefwert ohne ihn selbst."""
        out = {}
        if not measurement or measurement.get("treffer_bild") is None:
            return out
        for key, target in self.info(measurement["kamera"]).get("ziele", {}).items():
            if "steigung" not in target:
                continue
            held_out = next((row[2] for row in target["pruefung"] if row[0] == shot["id"]), None)
            if held_out is not None:
                out[key] = held_out
                continue
            x = row_values(measurement, shot["schlaeger"], target["kennzahlen"])
            if x is not None:
                low, high = target["bereich"]
                margin = high - low
                value = float(np.dot(target["steigung"], x) + target["versatz"])
                out[key] = round(min(max(value, low - margin), high + margin), 2)
        return out
