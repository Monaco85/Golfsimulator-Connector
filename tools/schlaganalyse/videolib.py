"""Gemeinsame Bausteine fuer die Auswertung der Handy-Clips (Kamera "hinten").

Alle Zeitfenster werden in Millisekunden angegeben und ueber die echte Bildrate
(``recorded_fps`` aus hinten.json) in Frames umgerechnet. So laufen die Skripte mit
120-fps- und 240-fps-Clips gleich. Pixelgroessen werden auf die Bildbreite bezogen
(1080 px = Faktor 1), damit 720p- und 1080p-Clips dieselben Schwellen nutzen.
"""
import json
import os

import cv2
import numpy as np


def load_shot(folder, cam="hinten"):
    """Metadaten des Clips, Schlagdaten (shot.json) und Videopfad eines Schlagordners."""
    meta = json.load(open(os.path.join(folder, f"{cam}.json"), encoding="utf-8"))
    shot = json.load(open(os.path.join(folder, "shot.json"), encoding="utf-8"))
    return meta, shot, os.path.join(folder, f"{cam}.mp4")


def frames(ms, fps):
    """Millisekunden -> Anzahl Frames (mindestens 1)."""
    return max(1, int(round(ms * fps / 1000.0)))


def read(path, first, last):
    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    out = []
    for _ in range(last - first):
        ok, f = cap.read()
        if not ok:
            break
        out.append(f)
    cap.release()
    return out


def find_ball(gray, xmax_frac=0.65):
    """Hellster runder Fleck im linken Bildteil (Ball vor dem Schlag)."""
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
    roi = np.array([g[by - r:by + r, bx - r:bx + r].mean() for g in gray_frames])
    ref = roi[:frames(330, fps)].max()
    dark = roi < ref * 0.7
    for k in range(len(roi) - 1, 0, -1):
        if not dark[k]:
            return (bx, by), float(diam), k + 1
    return (bx, by), float(diam), None
