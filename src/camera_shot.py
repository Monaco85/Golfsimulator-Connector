"""Entscheidet, ob ein Kameraschlag an den Simulator geht, und mit welchen Werten.

Gesendet werden nur Werte, die das Modell als "brauchbar" einstuft und für deren Schläger es gelernt hat.
Fehlt einer der vier Flugwerte, geht der Schlag nicht raus: Ohne Spin zum Beispiel flöge der Ball falsch.
"""
from datetime import datetime, timezone

from src.shot_model import TARGETS

FLIGHT = ("speed", "vla", "hla", "total_spin")
CLUB = ("club_speed", "path", "face_to_target", "angle_of_attack")
MIN_CLUB_SHOTS = 3  # so viele Schläge mit diesem Schläger muss ein Wert gelernt haben
MAX_AGE = 30        # Sekunden seit der Kameraauslösung; spätere Clips sind Nachzügler


def usable(goals, key, club):
    goal = goals.get(key, {})
    return goal.get("urteil") == "brauchbar" and goal.get("schlaeger", {}).get(club, 0) >= MIN_CLUB_SHOTS


def missing(goals, club):
    """Namen der Flugwerte, die für diesen Schläger noch nicht gesendet werden dürfen."""
    return [TARGETS[key][0] for key in FLIGHT if not usable(goals, key, club)]


def simulator_values(guess, goals, club):
    """(Werte, None) oder (None, Grund)."""
    if not club:
        return None, "kein Schläger bekannt"
    lacking = missing(goals, club)
    if lacking:
        return None, f"für {club} noch nicht brauchbar: {', '.join(lacking)}"
    if any(key not in guess for key in FLIGHT):
        return None, "Treffer oder Schlägerkopf im Video nicht erkannt"
    if guess["speed"] <= 0 or guess["total_spin"] <= 0:
        return None, "Werte sind nicht plausibel"
    values = {key: guess[key] for key in FLIGHT}
    # Schlägerwerte nur vollständig: Eine 0 sähe im Simulator wie gemessen aus
    complete = all(usable(goals, key, club) and key in guess for key in CLUB)
    values.update({key: guess[key] if complete else 0 for key in CLUB})
    values["spin_axis"] = 0  # lernt das Modell nicht, der Ball fliegt ohne Kurve
    return values, None


def too_late(shot, clip, now=None):
    """Grund, wenn der Clip kein frischer Schlag ist, sonst None.

    Das Handy schickt Clips nach einem Verbindungsabbruch später nach. Die dürfen keinen Ball mehr auslösen.
    """
    try:
        started = datetime.fromisoformat(shot["received_at"])
        arrived = datetime.fromisoformat(clip["received_at"])
        age = ((now or datetime.now(timezone.utc)) - started).total_seconds()
    except (KeyError, TypeError, ValueError):
        return "Zeit der Auslösung unbekannt"
    if started >= arrived:  # shot.json entstand erst mit dem Clip, die Auslösung kam nie an
        return "Auslösung wurde nicht rechtzeitig gemeldet"
    return f"Clip kam zu spät ({age:.0f} s nach der Auslösung)" if age > MAX_AGE else None
