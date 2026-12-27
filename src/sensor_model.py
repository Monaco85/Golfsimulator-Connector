"""Lernt aus gleichzeitig gemessenen Schlägen, die Werte des Golfsensors an den Garmin R10 anzugleichen.

Gelernt wird nur der Unterschied zwischen R10 und Sensor. Mit wenigen Schlägen bleibt das Ergebnis dadurch
nahe an der Messung des Sensors. Der Fehler wird an Schlägen bestimmt, die beim Lernen nicht dabei waren,
und eine Korrektur gilt nur, wenn sie dort besser ist als der unkorrigierte Sensor.
"""
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import numpy as np

from src.shot_analysis import read_json, write_json
from src.shot_model import LOFTS, leave_one_out, number, solve

MIN_SHOTS = 10       # so viele Schläge braucht ein Wert, bevor er korrigiert wird
MAX_SHOTS = 300      # gelernt wird aus den neuesten
MATCH_SECONDS = 12   # so lange darf der R10 nach dem Sensor brauchen
EARLY_SECONDS = 3    # so viel früher darf er sich melden
ALPHA = 3.0
# Zielwert -> (Name, Einheit, Kennzahlen des Sensors)
TARGETS = {
    "club_speed": ("Schlägertempo", "mph", ("club_speed", "closure")),
    "speed": ("Balltempo", "mph", ("speed", "club_speed", "dyn_loft", "angle_of_attack")),
    "vla": ("Abflugwinkel", "°", ("vla", "dyn_loft", "angle_of_attack", "club_speed")),
    "hla": ("Startrichtung", "°", ("face_to_target", "path")),
    "total_spin": ("Spin", "rpm", ("total_spin", "club_speed", "dyn_loft", "angle_of_attack")),
    "spin_axis": ("Spinachse", "°", ("face_to_target", "path", "spin_axis")),
    "path": ("Schwungbahn", "°", ("path", "face_to_target")),
    "face_to_target": ("Schlagfläche", "°", ("face_to_target", "path", "closure")),
    "angle_of_attack": ("Eintreffwinkel", "°", ("angle_of_attack", "dyn_loft", "club_speed")),
}
# Fehlen dem R10 die Schlägerdaten, meldet er dafür 0
CLUB_VALUES = ("club_speed", "path", "face_to_target", "angle_of_attack")


def mishit(r10, club):
    """Klarer Fehltreffer (getoppt, Hosel, Spitze)? Daraus lernt das Modell nichts, es zöge nur alle anderen Schläge schief.

    Bei 30° endet die Anzeige der Spinachse des R10."""
    axis, side, launch = (r10.get(key) for key in ("spin_axis", "hla", "vla"))
    return (axis is not None and abs(axis) >= 29 or side is not None and abs(side) > 12
            or launch is not None and launch < LOFTS.get(club, 32) / 4)


def features(sensor, club, names):
    values = [number(sensor.get(name)) for name in names]
    return None if any(v is None for v in values) else [*values, float(LOFTS.get(club, 32))]


class SensorModel:
    def __init__(self, path, clock=time.monotonic):
        self.path, self.clock = Path(path), clock
        data = read_json(self.path, {})
        self.shots = [s for s in data.get("schlaege", [])
                      if isinstance(s, dict) and isinstance(s.get("sensor"), dict) and isinstance(s.get("r10"), dict)]
        if data.get("version") == 1:  # Bis dahin wurden Fehltreffer mitgelernt. Einmal abwählen, danach gilt der Haken
            for shot in self.shots:
                if shot.get("lernen") and mishit(shot["r10"], shot.get("schlaeger")):
                    shot.update(lernen=False, hinweis="Fehltreffer")
        self.waiting = self.early = None
        self.targets = {}
        self.train()

    def sensor_shot(self, sensor, club):
        """Merkt den Sensorschlag, bis der R10 seine Werte liefert. Ein neuer ersetzt einen alten ohne R10-Werte.

        War der R10 schneller, passt beides gleich zusammen: Rückgabe wie r10_shot, sonst None."""
        early, self.early = self.early, None
        if early and self.clock() - early[0] <= EARLY_SECONDS:
            return self.pair(sensor, club, early[1], early[2], early[0] - self.clock())
        self.waiting = (self.clock(), dict(sensor), club)
        return None

    def r10_shot(self, r10, club):
        """Ordnet R10-Werte dem Sensorschlag zu. Rückgabe: (Schlag oder None, Meldung)."""
        waiting, self.waiting = self.waiting, None
        if waiting is None or self.clock() - waiting[0] > MATCH_SECONDS:
            self.early = (self.clock(), dict(r10), club)
            return None, "R10-Schlag, der Sensor hat noch nichts gemeldet"
        at, sensor, sensor_club = waiting
        self.early = None
        return self.pair(sensor, sensor_club, r10, club, self.clock() - at)

    def pair(self, sensor, sensor_club, r10, club, delay):
        r10 = {key: number(r10.get(key)) for key in TARGETS}
        if not r10["club_speed"]:
            r10.update(dict.fromkeys(CLUB_VALUES))
        shot = {"id": uuid4().hex, "zeit": datetime.now().astimezone().isoformat(timespec="seconds"),
                "schlaeger": sensor_club or club, "verzug": round(delay, 2), "sensor": dict(sensor), "r10": r10,
                "lernen": True, "hinweis": ""}
        measured, truth = ("club_speed", r10["club_speed"]) if r10["club_speed"] else ("speed", r10["speed"])
        if sensor.get("saturated"):
            shot.update(lernen=False, hinweis="Gyro am Anschlag")
        elif sensor.get("no_ball"):
            shot.update(lernen=False, hinweis="ohne Ball")
        elif not truth or not 0.6 < sensor[measured] / truth < 1.67:
            shot.update(lernen=False, hinweis="passt nicht zusammen")
        elif mishit(r10, shot["schlaeger"]):
            shot.update(lernen=False, hinweis="Fehltreffer")
        self.shots.append(shot)
        self.save()
        self.train()
        return shot, shot["hinweis"] or "gelernt"

    def set_training(self, shot_id, on):
        """shot_id None: alle Schläge"""
        for shot in self.shots:
            if shot_id in (None, shot["id"]):
                shot["lernen"] = bool(on)
        self.save()
        self.train()

    def save(self):
        write_json(self.path, {"version": 2, "schlaege": self.shots})

    def train(self):
        self.targets = {}
        used = [s for s in self.shots if s.get("lernen")][-MAX_SHOTS:]
        for key, (_, _, names) in TARGETS.items():
            rows = []
            for shot in used:
                x = features(shot["sensor"], shot.get("schlaeger"), names)
                y, base = number(shot["r10"].get(key)), number(shot["sensor"].get(key))
                if x is not None and y is not None and base is not None:
                    rows.append((shot["id"], x, y, base))
            target = self.targets[key] = {"anzahl": len(rows), "gilt": False}
            if len(rows) < MIN_SHOTS:
                continue
            x, y, base = (np.array([row[i] for row in rows], float) for i in (1, 2, 3))
            gap = y - base
            predicted = np.clip(leave_one_out(x, gap, ALPHA), gap.min(), gap.max())
            slope, offset = solve(x, gap, ALPHA)
            before, after = float(np.abs(gap).mean()), float(np.abs(gap - predicted).mean())
            target.update(steigung=slope, versatz=offset, bereich=(float(gap.min()), float(gap.max())),
                          roh=before, angelernt=after, gilt=after < before,
                          pruefung={row[0]: float(b + p) for row, b, p in zip(rows, base, predicted)})

    def correct(self, sensor, club, shot_id=None):
        """Sensorwerte, wo gelernt an den R10 angeglichen. Mit shot_id: Prüfwert, der diesen Schlag nicht kennt."""
        out = {}
        for key, (_, _, names) in TARGETS.items():
            out[key], target = sensor[key], self.targets[key]
            if not target["gilt"]:
                continue
            if shot_id in target["pruefung"]:
                out[key] = round(target["pruefung"][shot_id], 2)
                continue
            gap = float(np.dot(target["steigung"], features(sensor, club, names)) + target["versatz"])
            out[key] = round(sensor[key] + min(max(gap, target["bereich"][0]), target["bereich"][1]), 2)
        for key in ("club_speed", "speed", "total_spin"):
            out[key] = max(out[key], 0.0)
        return out
