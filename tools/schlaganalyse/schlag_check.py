"""Prueft neue Handy-Clips: Bildrate, Verschlusszeit, Treffmoment und Schaerfe.

Aufruf:
    python tools/schlaganalyse/schlag_check.py <phone-shots-Ordner> <Ausgabeordner>

Pro Schlag entsteht ein Kontaktbogen (9 Bilder rund um den Treffmoment, Abstand ca. 5 ms)
und eine Zeile in uebersicht.csv. Die Spalte "ballspur_d" ist die Laenge des Ballstreifens
im ersten Frame nach dem Treffer in Balldurchmessern: je kuerzer, desto schaerfer.
"""
import csv
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from videolib import frames, impact, load_shot, read  # noqa: E402


def streak_length(gray_after, gray_before, bx, by, diam):
    """Laengster heller neuer Streifen rechts vom Ball (Ballflug), in Balldurchmessern."""
    d = gray_after.astype(np.int16) - gray_before.astype(np.int16)
    m = ((d > 22) & (gray_after > 55)).astype(np.uint8)
    x0, x1 = bx + int(0.8 * diam), bx + int(12 * diam)
    y0, y1 = max(0, by - int(5 * diam)), by + int(6 * diam)
    win = np.zeros_like(m)
    win[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    win = cv2.morphologyEx(win, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(win)
    best = 0.0
    for i in range(1, n):
        if st[i][4] < 0.2 * diam * diam:
            continue
        ys, xs = np.nonzero(lab == i)
        pts = np.stack([xs, ys], 1).astype(float)
        c = pts.mean(0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        proj = (pts - c) @ vt[0]
        length = proj.max() - proj.min()
        if len(pts) / max(length, 1) < 1.4 * diam:
            best = max(best, length / diam)
    return best


def check(folder, out):
    meta, shot, video = load_shot(folder)
    fps = float(meta.get("recorded_fps") or meta["fps"])
    trig = int(float(meta["trigger"]) * fps)
    first = max(0, trig - frames(1250, fps))
    clip = read(video, first, trig + frames(80, fps))
    gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in clip]
    row = {"schlag": os.path.basename(folder), "fps": round(fps, 1), "aufloesung": f"{meta['w']:.0f}x{meta['h']:.0f}",
           "verschluss": f"1/{1e6 / meta['exp_us']:.0f}" if meta.get("exp_us") else "", "iso": meta.get("iso", "")}
    ref = shot.get("reference") or {}
    row.update({k: ref.get(k, "") for k in ("club_speed", "speed", "vla", "hla", "path", "angle_of_attack")})
    found = impact(gray, fps) if gray else None
    if not found or found[2] is None:
        row["hinweis"] = "Ball oder Treffmoment nicht gefunden"
        return row
    (bx, by), diam, i0 = found
    row.update(ball_px=round(diam, 1), treffer_s=round((first + i0) / fps, 4),
               r10_latenz_ms=round((trig - first - i0) * 1000 / fps))
    before = gray[max(0, i0 - frames(65, fps))]
    if i0 < len(gray):
        row["ballspur_d"] = round(streak_length(gray[i0], before, bx, by, diam), 2)
    step = frames(5, fps)
    tiles = []
    for k in range(i0 - 4 * step, i0 + 5 * step, step):
        if 0 <= k < len(clip):
            f = clip[k].copy()
            cv2.circle(f, (bx, by), int(diam / 2) + 3, (255, 0, 0), 1)
            crop = f[max(0, by - int(8 * diam)):by + int(8 * diam), max(0, bx - int(6 * diam)):bx + int(14 * diam)]
            crop = cv2.resize(crop, (400, int(400 * crop.shape[0] / max(1, crop.shape[1]))))
            cv2.putText(crop, f"{(k - i0) * 1000 / fps:+.1f} ms", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            tiles.append(crop)
    if tiles:
        h = min(t.shape[0] for t in tiles)
        tiles = [t[:h] for t in tiles]
        while len(tiles) % 3:
            tiles.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)])
        cv2.imwrite(os.path.join(out, f"{row['schlag'][-12:]}.jpg"), sheet)
    if fps < 200:
        row["hinweis"] = "nur %.0f fps" % fps
    return row


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    root, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    rows = []
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if os.path.isfile(os.path.join(folder, "hinten.mp4")) and os.path.isfile(os.path.join(folder, "hinten.json")):
            row = check(folder, out)
            rows.append(row)
            print(", ".join(f"{k}={v}" for k, v in row.items() if v != ""))
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(out, "uebersicht.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
