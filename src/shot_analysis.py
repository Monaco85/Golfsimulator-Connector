"""Auswertung der Handy-Clips fuer den Debugger und tools/schlaganalyse.

Alle Zeitfenster sind in Millisekunden angegeben und werden ueber die echte Bildrate
(``recorded_fps`` aus <kamera>.json) in Frames umgerechnet, damit 120- und 240-fps-Clips
gleich laufen. Pixelgroessen beziehen sich auf die Bildbreite (1080 px = Faktor 1).

Gemessen wird nur, was sich im Bild sicher erkennen laesst: Ballposition vor dem Schlag,
Treffmoment, Latenz des R10-Ausloesers und der Ballstreifen im ersten Bild nach dem Treffer
(Laenge in Balldurchmessern und Winkel im Bild). Der Kontaktbogen zeigt 9 Bilder rund um den
Treffer, damit man Schlaegerkopf, Schaerfe und Licht selbst beurteilen kann.
"""
import json
import os

import cv2
import numpy as np


def load_shot(folder, cam="hinten"):
    """Metadaten des Clips, Schlagdaten (shot.json) und Videopfad eines Schlagordners."""
    with open(os.path.join(folder, f"{cam}.json"), encoding="utf-8") as file:
        meta = json.load(file)
    with open(os.path.join(folder, "shot.json"), encoding="utf-8") as file:
        shot = json.load(file)
    return meta, shot, os.path.join(folder, f"{cam}.mp4")


def frames(ms, fps):
    """Millisekunden -> Anzahl Frames (mindestens 1)."""
    return max(1, int(round(ms * fps / 1000.0)))


def read(path, first, last):
    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    out = []
    for _ in range(last - first):
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    cap.release()
    return out


def find_ball(gray, xmax_frac=0.65):
    """Hellster runder Fleck im linken Bildteil: (Flaeche, Mittelpunkt, Durchmesser) oder None."""
    s = gray.shape[1] / 1080.0
    _, th = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 170, 255, cv2.THRESH_BINARY)
    th[:, int(gray.shape[1] * xmax_frac):] = 0
    n, _, st, cen = cv2.connectedComponentsWithStats(th)
    best = None
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 150 * s * s < a < 2500 * s * s and 0.4 < w / h < 2.5 and a / (w * h) > 0.5:
            if best is None or a > best[0]:
                best = (a, cen[i], max(w, h))
    return best


def impact(gray_frames, fps):
    """Ballposition, Balldurchmesser und Index des ersten Frames, in dem der Ball weg ist."""
    b = None
    for k in range(0, min(len(gray_frames), frames(500, fps)), max(1, frames(40, fps))):
        b = find_ball(gray_frames[k])
        if b:
            break
    if b is None:
        return None
    (bx, by), diam = b[1], b[2]
    bx, by, r = int(bx), int(by), max(2, int(diam / 2))
    roi = np.array([g[max(0, by - r):by + r, max(0, bx - r):bx + r].mean() for g in gray_frames])
    ref = roi[:frames(330, fps)].max()
    dark = roi < ref * 0.7
    for k in range(len(roi) - 1, 0, -1):
        if not dark[k]:
            return (bx, by), float(diam), (k + 1 if k + 1 < len(roi) else None)
    return (bx, by), float(diam), None


def ball_streak(gray_after, gray_before, bx, by, diam):
    """Ballstreifen im Bild nach dem Treffer: (Laenge in Balldurchmessern, Winkel in Grad, Mittelpunkt).

    Neu helle, schmale Flecken in Flugrichtung (rechts vom Ball) gelten als Ball; breite Flecken
    sind der Schlaegerkopf. Winkel 0 = waagerecht nach rechts, positiv = im Bild nach unten.
    """
    d = gray_after.astype(np.int16) - gray_before.astype(np.int16)
    m = ((d > 22) & (gray_after > 55)).astype(np.uint8)
    x0, x1 = bx + int(0.8 * diam), bx + int(12 * diam)
    y0, y1 = max(0, by - int(5 * diam)), by + int(6 * diam)
    win = np.zeros_like(m)
    win[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    win = cv2.morphologyEx(win, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(win)
    best = None
    for i in range(1, n):
        if st[i][4] < 0.2 * diam * diam:
            continue
        ys, xs = np.nonzero(lab == i)
        pts = np.stack([xs, ys], 1).astype(float)
        c = pts.mean(0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        v = vt[0] if vt[0][0] >= 0 else -vt[0]
        length = float(np.ptp((pts - c) @ v))
        if len(pts) / max(length, 1) < 1.4 * diam and (best is None or length > best[0] * diam):
            best = (length / diam, float(np.degrees(np.arctan2(v[1], v[0]))), (float(c[0]), float(c[1])))
    return best


def contact_sheet(clip, i0, bx, by, diam, fps, streak=None):
    """9 Bilder im Abstand von ca. 5 ms rund um den Treffer, mit Ball und Ballstreifen markiert."""
    step = frames(5, fps)
    tiles = []
    for k in range(i0 - 4 * step, i0 + 5 * step, step):
        if not 0 <= k < len(clip):
            continue
        f = clip[k].copy()
        cv2.circle(f, (bx, by), int(diam / 2) + 3, (255, 0, 0), 1)
        if k == i0 and streak:
            (cx, cy), angle = streak[2], np.radians(streak[1])
            half = streak[0] * diam / 2
            dx, dy = half * np.cos(angle), half * np.sin(angle)
            cv2.line(f, (int(cx - dx), int(cy - dy)), (int(cx + dx), int(cy + dy)), (0, 0, 255), 2)
        crop = f[max(0, by - int(8 * diam)):by + int(8 * diam), max(0, bx - int(6 * diam)):bx + int(14 * diam)]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, (400, int(400 * crop.shape[0] / max(1, crop.shape[1]))))
        cv2.putText(crop, f"{(k - i0) * 1000 / fps:+.1f} ms", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        tiles.append(crop)
    if not tiles:
        return None
    h = min(t.shape[0] for t in tiles)
    tiles = [t[:h] for t in tiles]
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    return np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)])


def analyze(folder, cam="hinten", sheet_path=None):
    """Wertet einen Clip aus und schreibt optional den Kontaktbogen. Liefert ein dict mit Messwerten."""
    meta, shot, video = load_shot(folder, cam)
    fps = float(meta.get("recorded_fps") or meta["fps"])
    trig = int(float(meta["trigger"]) * fps)
    first = max(0, trig - frames(1250, fps))
    clip = read(video, first, trig + frames(80, fps))
    gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in clip]
    row = {"schlag": os.path.basename(os.path.normpath(folder)), "kamera": cam, "fps": round(fps, 1),
           "aufloesung": f"{meta['w']:.0f}x{meta['h']:.0f}",
           "verschluss": f"1/{1e6 / meta['exp_us']:.0f}" if meta.get("exp_us") else "", "iso": meta.get("iso", ""),
           "schlaeger": shot.get("club") or "", "balltyp": shot.get("ball_type", "")}
    ref = shot.get("reference") or {}
    row.update({k: ref.get(k, "") for k in ("club_speed", "speed", "vla", "hla", "path", "angle_of_attack")})
    if gray:
        row["helligkeit"] = round(float(np.mean([g.mean() for g in gray[:frames(300, fps)]])), 1)
    found = impact(gray, fps) if gray else None
    if not found or found[2] is None:
        row["hinweis"] = "Ball oder Treffmoment nicht gefunden"
        return row
    (bx, by), diam, i0 = found
    row.update(ball_px=round(diam, 1), treffer_s=round((first + i0) / fps, 4),
               r10_latenz_ms=round((trig - first - i0) * 1000 / fps))
    streak = ball_streak(gray[i0], gray[max(0, i0 - frames(65, fps))], bx, by, diam)
    if streak:
        row["ballspur_d"] = round(streak[0], 2)
        row["ballspur_winkel"] = round(streak[1], 1)
    if sheet_path:
        sheet = contact_sheet(clip, i0, bx, by, diam, fps, streak)
        if sheet is not None:
            cv2.imwrite(str(sheet_path), sheet)
            row["bogen"] = str(sheet_path)
    hints = []
    if fps < 200:
        hints.append("nur %.0f fps" % fps)
    if meta.get("exp_us") and meta["exp_us"] > 2000:
        hints.append("Verschluss zu lang, mehr Licht")
    if not streak:
        hints.append("Ballstreifen nicht gefunden")
    if hints:
        row["hinweis"] = ", ".join(hints)
    return row


def live_check(jpeg):
    """Schnellcheck eines Live-Bilds: (Bild BGR mit Markierung, Helligkeit 0..255, Ball gefunden)."""
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None, 0.0, False
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ball = find_ball(gray, xmax_frac=1.0)
    if ball:
        (x, y), d = ball[1], ball[2]
        cv2.circle(image, (int(x), int(y)), int(d / 2) + 4, (0, 255, 0), 2)
    return image, float(gray.mean()), ball is not None
