"""Prueft neue Handy-Clips ohne den Connector: Bildrate, Verschlusszeit, Treffmoment, Schlaegerkopf.

Aufruf (aus dem Repo-Ordner):
    python tools/schlaganalyse/schlag_check.py <phone-shots-Ordner> <Ausgabeordner>

Pro Clip entsteht ein Kontaktbogen (9 Bilder rund um den Treffmoment) und eine Zeile in uebersicht.csv.
Die Auswertung ist dieselbe wie im Connector (src/shot_analysis.py) und legt wie dort messung-<kamera>.json
und fenster-<kamera>.npz im Schlagordner ab. Videos und R10-Werte bleiben unveraendert.
"""
import csv
import os
import sys

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.phone_capture import CAMERAS  # noqa: E402
from src.shot_analysis import contact_sheet, measure  # noqa: E402
from src.shot_model import ShotModel, shot_folders  # noqa: E402


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    root, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    model, rows = ShotModel(root), []
    for folder in shot_folders(root):
        for cam in sorted(CAMERAS):
            if not (folder / f"{cam}.mp4").is_file():
                continue
            result = measure(folder, cam, model.detector(cam))
            sheet = contact_sheet(folder, cam, result)
            if sheet is not None:
                cv2.imencode(".jpg", sheet)[1].tofile(os.path.join(out, f"{folder.name[-12:]}-{cam}.jpg"))
            row = {"schlag": folder.name, "kamera": cam, "fps": result["fps"], "verschluss_us": result["verschluss_us"],
                   "iso": result["iso"], "treffer_bild": result.get("treffer_bild"),
                   "kopf_bilder": len(result["kopf"]), **result["merkmale"], "hinweis": result["hinweis"]}
            rows.append(row)
            print(", ".join(f"{k}={v}" for k, v in row.items() if v not in ("", None)))
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(out, "uebersicht.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
