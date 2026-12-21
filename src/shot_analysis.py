"""Auswertung der Handy-Clips: Ball, Treffer, Schlaegerkopf und Ballspur.

``measure`` misst einen Clip. Was von Hand gesetzt wurde (``marken-<kamera>.json``), hat Vorrang vor
der automatischen Erkennung. Ergebnis: ``messung-<kamera>.json`` und die Suchfenster rund um den
Ball (``fenster-<kamera>.npz``), damit das Nachlernen ohne erneutes Videolesen geht.

Bildnummern zaehlen ab Clipanfang, Pixel gelten im Originalbild. Verhaeltnisse werden in
Balldurchmessern (D) angegeben: 1 D = 42,67 mm.
"""
import json
import math
import os
from pathlib import Path

import cv2
import numpy as np

from src.club_tracking import OFFSETS, background, difference, guess, to_px, to_rel

VERSION = 2
BALL_M = 0.04267
MPH = 2.236936
MIN_CONFIDENCE = 0.25


def read_json(path, default=None):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else default
    except (OSError, ValueError):
        return default


def write_json(path, data):
    temp = Path(str(path) + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def frames(ms, fps):
    """Millisekunden -> Anzahl Bilder (mindestens 1)."""
    return max(1, int(round(ms * fps / 1000.0)))


def read(path, first, last, gray=False):
    cap = cv2.VideoCapture(str(path))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, first)
        out = []
        for _ in range(last - first):
            ok, frame = cap.read()
            if not ok:
                break
            out.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if gray else frame)
        return out
    finally:
        cap.release()


def recorded_fps(meta):
    return float(meta.get("recorded_fps") or meta.get("fps") or 240)


def search_window(folder, meta):
    """Bildbereich, in dem der Treffer liegen muss. Hängt davon ab, wer ausgelöst hat."""
    fps, name = recorded_fps(meta), Path(folder).name
    trigger, total = int(float(meta["trigger"]) * fps), int(float(meta["dur"]) * fps)
    before, after = {"camera": (0.3, 3.0), "foam": (1.2, 0.3)}.get(name.split("-")[0], (1.25, 0.08))
    return max(0, trigger - int(before * fps)), min(total, trigger + int(after * fps)), total


def find_ball(gray, xmax_frac=0.65, hint=None):
    """Hellster runder Fleck: (Flaeche, Mittelpunkt, Durchmesser) oder None.

    ``hint`` = (x, y, Durchmesser) der letzten von Hand gesetzten Ballposition dieser Kamera.
    """
    s = gray.shape[1] / 1080.0
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    for level in (170, 130):
        _, th = cv2.threshold(blurred, level, 255, cv2.THRESH_BINARY)
        if hint is None:
            th[:, int(gray.shape[1] * xmax_frac):] = 0
        n, _, st, cen = cv2.connectedComponentsWithStats(th)
        best = None
        for i in range(1, n):
            _, _, w, h, a = st[i]
            if not (150 * s * s < a < 2500 * s * s and 0.4 < w / h < 2.5 and a / (w * h) > 0.5):
                continue
            if hint is not None:
                distance = math.hypot(cen[i][0] - hint[0], cen[i][1] - hint[1]) / hint[2]
                if distance > 8 or not 0.5 < max(w, h) / hint[2] < 2:
                    continue
                score = -distance
            else:
                score = a
            if best is None or score > best[0]:
                best = (score, a, cen[i], max(w, h))
        if best:
            return best[1:]
    return None


def impact(gray_frames, fps, ball=None, hint=None, xmax_frac=0.65):
    """(Ballmitte, Durchmesser, Index des ersten Bilds ohne Ball); Index None, wenn der Ball liegen bleibt."""
    if ball is None:
        for k in range(0, min(len(gray_frames), frames(500, fps)), max(1, frames(40, fps))):
            found = find_ball(gray_frames[k], xmax_frac, hint)
            if found:
                ball = (float(found[1][0]), float(found[1][1]), float(found[2]))
                break
    if ball is None:
        return None
    bx, by, diam = ball
    x, y, r = int(bx), int(by), max(2, int(diam / 2))
    roi = np.array([g[max(0, y - r):y + r, max(0, x - r):x + r].mean() for g in gray_frames])
    bright = roi >= roi[:frames(330, fps)].max() * 0.7
    last = int(np.flatnonzero(bright)[-1]) if bright.any() else -1
    return (bx, by), diam, (last + 1 if 0 <= last < len(roi) - 1 else None)


def ball_streaks(gray_after, gray_before, ball, diam):
    """Schmale neue helle Flecken = moegliche Ballstreifen: [(Position in D, Laenge in D, Winkel)]."""
    reach = int(16 * diam)
    x0, y0 = max(0, int(ball[0]) - reach), max(0, int(ball[1]) - reach)
    area = np.s_[y0:int(ball[1]) + reach, x0:int(ball[0]) + reach]
    after = gray_after[area].astype(np.int16)
    mask = ((after - gray_before[area] > 22) & (after > 55)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        if st[i][4] < 0.4 * diam * diam:
            continue
        ys, xs = np.nonzero(lab == i)
        pts = np.stack([xs + x0, ys + y0], 1).astype(float)
        c = pts.mean(0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        length = float(np.ptp((pts - c) @ vt[0])) / diam
        width = len(pts) / max(length, 0.1) / diam ** 2
        position = to_rel(c, ball, diam)
        if 0.7 < length < 7 and 0.4 < width < 1.4 and math.hypot(*position) > 0.8:
            out.append((position, length, math.degrees(math.atan2(vt[0][1], vt[0][0]))))
    return out


def ball_flight(gray_frames, i0, ball, diam, marks=None):
    """Ballflug im Bild aus zwei aufeinanderfolgenden Bildern nach dem Treffer.

    Liefert Geschwindigkeit (D pro Bild), Trefferzeitpunkt (Bildnummer mit Nachkommastellen) und
    Punkte, oder None. ``marks`` = von Hand gesetzte Ballpositionen {Bildindex: (x, y) in D}.
    """
    last = min(len(gray_frames), i0 + 5)
    marks = marks or {}
    before = gray_frames[max(0, i0 - 15)]
    found = {k: [(marks[k], 0.0, 0.0)] if k in marks else ball_streaks(gray_frames[k], before, ball, diam)
             for k in range(max(1, i0 - 1), last)}
    best = None
    for a in found:
        for b in (a + 1, a + 2):
            for pa, la, wa in found[a]:
                for pb, lb, wb in found.get(b, []):
                    v = (np.array(pb) - pa) / (b - a)
                    speed = float(np.hypot(*v))
                    if not 0.7 < speed < 9:
                        continue
                    off = 1 - float(np.dot(v, pb)) / speed / math.hypot(*pb)
                    start = a - float(np.dot(pa, v)) / speed ** 2
                    if off > 0.02 or not i0 - 2.5 <= start <= i0 + 1:
                        continue
                    # Der Ballstreifen liegt in Flugrichtung, der Schlaegerkopf steht quer dazu
                    heading = math.atan2(v[1], v[0])
                    across = sum(max(0.0, abs(math.sin(math.radians(w) - heading)) - 0.3)
                                 for n, w in ((la, wa), (lb, wb)) if n > 1.5)
                    cost = off + 0.05 * across + 0.002 * (a - i0) ** 2 + 0.003 * (b - a - 1)
                    if la and lb:  # gleiche Belichtung = gleich langer Streifen
                        cost += 0.03 * abs(la - lb) / max(la, lb)
                    cost -= (a in marks) + (b in marks)
                    if best is None or cost < best[0]:
                        best = (cost, {"v": [float(v[0]), float(v[1])], "start": start,
                                       "punkte": {str(a): list(map(float, pa)), str(b): list(map(float, pb))}})
    return best[1] if best else None


def features(result):
    """Kennzahlen fuer das Modell. Der Ball liefert nur die Startrichtung, alles andere der Schlaegerkopf."""
    fps, impact_at = result["fps"], result["treffer_genau"] - result["treffer_bild"]
    heads = {int(k): h for k, h in result["kopf"].items()}
    ks = sorted(heads)[-3:]
    out = {}
    if len(ks) == 3 and ks[0] >= -5:
        ms = 1000.0 / fps
        t = np.array([(k - impact_at) * ms for k in ks])
        p = np.array([[heads[k]["x"], heads[k]["y"]] for k in ks])
        slope, at_impact = np.polyfit(t, p, 1)
        out.update(kopf_vx=slope[0], kopf_vy=slope[1], kopf_v=float(np.hypot(*slope)),
                   kopf_x=at_impact[0], kopf_y=at_impact[1])
        every = sorted(heads)
        times = [(k - impact_at) * ms for k in every]
        if times[0] <= -10:
            out["kopf_x12"] = np.interp(-12.0, times, [heads[k]["x"] for k in every])
            out["kopf_y12"] = np.interp(-12.0, times, [heads[k]["y"] for k in every])
    if result.get("ballflug"):
        vx, vy = result["ballflug"]["v"]
        speed = math.hypot(vx, vy)
        out.update(ball_dx=vx / speed, ball_dy=vy / speed)
    return {k: round(float(v), 5) for k, v in out.items()}


def direct_values(result):
    """Werte ohne Modell, nur fuer die seitliche Kamera: Der Ball selbst ist der Massstab.

    Gilt, wenn die Kamera waagerecht und rechtwinklig zur Ziellinie steht.
    """
    if result["kamera"] != "seitlich":
        return {}
    out, f = {}, result["merkmale"]
    if "kopf_v" in f:
        out["club_speed"] = round(f["kopf_v"] * 1000 * BALL_M * MPH, 1)
        out["angle_of_attack"] = round(math.degrees(math.atan2(-f["kopf_vy"], abs(f["kopf_vx"]))), 1)
    if "ball_dx" in f:
        out["vla"] = round(math.degrees(math.atan2(-f["ball_dy"], abs(f["ball_dx"]))), 1)
        out["speed"] = round(math.hypot(*result["ballflug"]["v"]) * result["fps"] * BALL_M * MPH, 1)
    return out


def detect_heads(diffs, detector, impact_frame, ball, diam, marks):
    """Schlaegerkopf je Bild: Handmarke, sonst gelernter Detektor, sonst Startvorschlag."""
    heads = {}
    for offset in OFFSETS:
        points, frame = marks.get("kopf", {}), str(impact_frame + offset)
        if frame in points and points[frame] is None:  # von Hand entfernt
            continue
        if manual := points.get(frame):
            x, y = to_rel(manual, ball, diam)
            heads[str(offset)] = {"x": x, "y": y, "sicher": 1.0, "quelle": "hand"}
            continue
        if offset not in diffs:
            continue
        learned = detector is not None and detector.ready
        found = detector.find(diffs[offset], offset) if learned else guess(diffs[offset], offset)
        if found and found[1] >= MIN_CONFIDENCE:
            (x, y), confidence = found
            heads[str(offset)] = {"x": round(x, 3), "y": round(y, 3), "sicher": round(confidence, 2),
                                  "quelle": "modell" if learned else "vorschlag"}
    return heads


def finish(result, diffs, detector, marks):
    """Teil der Auswertung, der ohne Video auskommt (auch nach dem Nachlernen)."""
    result["kopf"] = detect_heads(diffs, detector, result["treffer_bild"], result["ball"][:2], result["ball"][2], marks)
    result["merkmale"] = features(result)
    result["direkt"] = direct_values(result)
    result["bestaetigt"] = bool(marks.get("bestaetigt"))
    hints = []
    if result["fps"] < 200:
        hints.append(f"nur {result['fps']:.0f} fps")
    if (result.get("verschluss_us") or 0) > 2000:
        hints.append("Verschluss zu lang, mehr Licht")
    if "kopf_v" not in result["merkmale"]:
        hints.append("Schlägerkopf nicht sicher gefunden")
    if not result.get("ballflug"):
        hints.append("Ballspur nicht gefunden")
    result["hinweis"] = ", ".join(hints)
    return result


def measure(folder, cam, detector=None):
    """Misst einen Clip und legt messung-<kamera>.json und fenster-<kamera>.npz im Schlagordner ab."""
    folder = Path(folder)
    meta = json.loads((folder / f"{cam}.json").read_text(encoding="utf-8"))
    marks = read_json(folder / f"marken-{cam}.json", {})
    fps, video = recorded_fps(meta), folder / f"{cam}.mp4"
    first, last, total = search_window(folder, meta)
    result = {"version": VERSION, "kamera": cam, "fps": round(fps, 2), "groesse": [int(meta["w"]), int(meta["h"])],
              "verschluss_us": meta.get("exp_us"), "iso": meta.get("iso"), "ausloeser_bild": int(float(meta["trigger"]) * fps)}
    hint = (read_json(folder.parent / f"kamera-{cam}.json", {}) or {}).get("ball")
    wide = 1.0 if cam == "seitlich" else 0.65
    manual_ball, manual_impact = marks.get("ball"), marks.get("treffer")
    if manual_impact is not None:
        first, last = max(0, manual_impact - int(0.8 * fps)), min(total, manual_impact + frames(80, fps))
    gray = read(video, first, last, gray=True)
    found = impact(gray, fps, manual_ball, hint, wide) if gray else None
    if manual_impact is None and (not found or found[2] is None):
        # R10 hat sich spaeter gemeldet als sonst: den ganzen Clip absuchen
        whole = read(video, 0, total, gray=True)
        second = impact(whole, fps, manual_ball, hint, wide) if whole else None
        if second and second[2] is not None:
            first, gray, found = 0, whole, second
    result["helligkeit"] = round(float(np.mean([g.mean() for g in gray[:60:6]])), 1) if gray else 0.0
    if found:
        result["ball"] = [round(float(v), 1) for v in (*found[0], found[1])]
    index = manual_impact - first if manual_impact is not None else found[2] if found else None
    (folder / f"fenster-{cam}.npz").unlink(missing_ok=True)
    if not found or index is None or not 8 <= index < len(gray):
        result.update(kopf={}, merkmale={}, direkt={},
                      hinweis="Ball nicht gefunden" if not found else "Treffmoment nicht gefunden")
        write_json(folder / f"messung-{cam}.json", result)
        return result
    ball, diam = found[0], found[1]
    flight_marks = {int(k) - first: to_rel(p, ball, diam) for k, p in marks.get("ballflug", {}).items()}
    flight = ball_flight(gray, index, ball, diam, flight_marks)
    exact = index - 0.5
    if flight:
        start = flight.pop("start")
        flight["punkte"] = {str(int(k) + first): p for k, p in flight["punkte"].items()}
        if manual_impact is None:
            exact, index = start, max(8, math.ceil(start))
        elif abs(start - index) <= 1.5:
            exact = start
    result.update(treffer_bild=index + first, treffer_genau=round(exact + first, 3), ballflug=flight,
                  r10_latenz_ms=round((result["ausloeser_bild"] - first - exact) * 1000 / fps))
    back = background(gray, index, fps)
    diffs = {k: difference(gray[index + k], back, ball, diam) for k in OFFSETS if index + k >= 0}
    np.savez_compressed(folder / f"fenster-{cam}.npz", **{str(k): d.astype(np.float16) for k, d in diffs.items()})
    finish(result, diffs, detector, marks)
    write_json(folder / f"messung-{cam}.json", result)
    return result


def load_windows(folder, cam):
    try:
        with np.load(Path(folder) / f"fenster-{cam}.npz") as data:
            return {int(k): data[k].astype(np.float32) for k in data.files}
    except (OSError, ValueError):
        return {}


def remeasure(folder, cam, detector):
    """Schlaegerkopf mit neuem Detektor suchen, ohne das Video neu zu lesen."""
    folder = Path(folder)
    result = read_json(folder / f"messung-{cam}.json")
    if not result or result.get("version") != VERSION or result.get("treffer_bild") is None:
        return result
    finish(result, load_windows(folder, cam), detector, read_json(folder / f"marken-{cam}.json", {}))
    write_json(folder / f"messung-{cam}.json", result)
    return result


def current_measurement(folder, cam):
    """Gespeicherte Messung, falls sie zu Clip, Marken und Programmversion passt."""
    folder = Path(folder)
    path = folder / f"messung-{cam}.json"
    result = read_json(path)
    if not result or result.get("version") != VERSION:
        return None
    newest = max((folder / name).stat().st_mtime for name in (f"{cam}.mp4", f"marken-{cam}.json")
                 if (folder / name).is_file())
    return result if path.stat().st_mtime >= newest else None


def head_px(result, offset):
    head = result["kopf"].get(str(offset))
    return to_px((head["x"], head["y"]), result["ball"][:2], result["ball"][2]) if head else None


def contact_sheet(folder, cam, result):
    """9 Bilder rund um den Treffer mit Ball (blau), Schlaegerkopf (gold) und Ballflug (rot)."""
    if result.get("treffer_bild") is None:
        return None
    (bx, by, diam), center = result["ball"], result["treffer_bild"]
    tiles = []
    for i, image in enumerate(read(Path(folder) / f"{cam}.mp4", center - 5, center + 4)):
        offset = i - 5
        cv2.circle(image, (int(bx), int(by)), int(diam / 2) + 3, (255, 90, 0), 1)
        if point := head_px(result, offset):
            cv2.circle(image, tuple(map(int, point)), int(diam / 3), (140, 209, 244), 2)
        flight = (result.get("ballflug") or {}).get("punkte", {}).get(str(center + offset))
        if flight:
            cv2.circle(image, tuple(map(int, to_px(flight, (bx, by), diam))), int(diam / 3), (0, 0, 255), 2)
        reach = int(10 * diam)
        tile = cv2.copyMakeBorder(image, reach, reach, reach, reach, cv2.BORDER_CONSTANT)
        tile = cv2.resize(tile[int(by):int(by) + 2 * reach, int(bx):int(bx) + 2 * reach], (360, 360))
        cv2.putText(tile, f"{offset * 1000 / result['fps']:+.1f} ms", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (0, 255, 255), 2)
        tiles.append(tile)
    tiles += [np.zeros((360, 360, 3), np.uint8)] * (9 - len(tiles))
    return np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, 9, 3)])


def live_check(jpeg):
    """Schnellcheck eines Live-Bilds: (Bild mit Markierung, Helligkeit 0..255, Ball gefunden)."""
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None, 0.0, False
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ball = find_ball(gray, xmax_frac=1.0)
    if ball:
        (x, y), d = ball[1], ball[2]
        cv2.circle(image, (int(x), int(y)), int(d / 2) + 4, (0, 255, 0), 2)
    return image, float(gray.mean()), ball is not None
