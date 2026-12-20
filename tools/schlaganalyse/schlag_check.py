"""Prueft neue Handy-Clips: Bildrate, Verschlusszeit, Treffmoment und Schaerfe.

Aufruf (aus dem Repo-Ordner):
    python tools/schlaganalyse/schlag_check.py <phone-shots-Ordner> <Ausgabeordner>

Pro Schlag entsteht ein Kontaktbogen (9 Bilder rund um den Treffmoment, Abstand ca. 5 ms)
und eine Zeile in uebersicht.csv. "ballspur_d" ist die Laenge des Ballstreifens im ersten
Frame nach dem Treffer in Balldurchmessern (je kuerzer, desto schaerfer), "ballspur_winkel"
sein Winkel im Bild. Die Auswertung selbst steckt in src/shot_analysis.py, die auch der
Debugger im Connector benutzt.
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.shot_analysis import analyze  # noqa: E402


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    root, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    rows = []
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        for cam in ("hinten", "seitlich"):
            if os.path.isfile(os.path.join(folder, f"{cam}.mp4")) and os.path.isfile(os.path.join(folder, f"{cam}.json")):
                row = analyze(folder, cam, os.path.join(out, f"{name[-12:]}-{cam}.jpg"))
                row.pop("bogen", None)
                rows.append(row)
                print(", ".join(f"{k}={v}" for k, v in row.items() if v != ""))
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(out, "uebersicht.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
