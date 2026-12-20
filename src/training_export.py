"""Export labeled camera sessions as portable, per-club JSONL datasets."""
import json
import math
import re
import shutil
import tempfile
from pathlib import Path

from src.phone_capture import CAMERAS, SHOT_ID, utc_now, write_json


def club_code(value):
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    if match := re.fullmatch(r"([1-9])([IWH])", value):
        value = match[2] + match[1]
    return value if re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,15}", value) else None


def read_record(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def reference_present(reference):
    if not isinstance(reference, dict):
        return False
    speed = reference.get("speed")
    return type(speed) in (float, int) and math.isfinite(speed) and speed > 0


def recorded_shots(source):
    source = Path(source)
    if not source.is_dir():
        return []
    return sorted(
        folder for folder in source.iterdir()
        if folder.is_dir() and SHOT_ID.fullmatch(folder.name)
    )


def save_shot_outcome(folder, outcome, club=None):
    folder = Path(folder)
    if outcome not in ("misshit", "unmarked") or not SHOT_ID.fullmatch(folder.name):
        raise ValueError("Ungültige Schlagmarkierung.")
    if not any((folder / f"{role}.mp4").is_file() for role in CAMERAS):
        raise ValueError("Für diesen Schlag ist noch kein Clip angekommen.")
    club = club_code(club)
    if outcome == "misshit" and not club:
        raise ValueError("Für den Misshit fehlt das Schlägerkürzel.")
    write_json(folder / "annotation.json", {"outcome": outcome, "club": club, "annotated_at": utc_now()})


def export_training_data(source, destination):
    source = Path(source)
    if not source.is_dir():
        raise ValueError("Es sind noch keine Handyaufnahmen gespeichert.")
    export = Path(tempfile.mkdtemp(prefix="Golf-Training-", dir=destination))
    datasets = {}
    review = []
    for folder in recorded_shots(source):
        shot = read_record(folder / "shot.json")
        annotation = read_record(folder / "annotation.json")
        misshit = annotation.get("outcome") == "misshit"
        club = club_code(annotation.get("club") if misshit else None) or club_code(shot.get("club"))
        reference = shot.get("reference")
        videos = []
        for role in sorted(CAMERAS):
            video = folder / f"{role}.mp4"
            metadata = read_record(folder / f"{role}.json")
            if not video.is_file() or not video.stat().st_size:
                continue
            relative = Path("clips") / folder.name / video.name
            target = export / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(video, target)
            videos.append({"role": role, "video": relative.as_posix(), "metadata": metadata})

        reasons = []
        if not misshit and shot.get("source") not in {"garmin_r10", "camera_takeaway"}:
            reasons.append("test_or_unconfirmed_source")
        if not misshit and shot.get("ball_type") != "original":
            reasons.append("not_original_ball")
        if not club:
            reasons.append("missing_club")
        if not misshit and not reference_present(reference):
            reasons.append("missing_r10_reference")
        if not videos:
            reasons.append("missing_video")
        elif not any(video["metadata"] for video in videos):
            reasons.append("missing_video_metadata")
        row = {
            "schema": 1, "shot_id": folder.name, "group_id": folder.name, "club": club,
            "recorded_at": shot.get("received_at"), "trigger_source": shot.get("source"),
            "ball_type": shot.get("ball_type"), "label": "shot" if not reasons else None,
            "outcome": "misshit" if misshit else "unmarked",
            "annotated_at": annotation.get("annotated_at") if misshit else None,
            "reference": reference if reference_present(reference) else None, "r10_raw": shot.get("r10_raw"),
            "reference_received_at": shot.get("reference_received_at"),
            "reference_match": shot.get("reference_match"),
            "units": {name: shot.get(f"{name}_unit") for name in ("speed", "angle", "spin")},
            "impact_time_seconds": None, "videos": videos,
        }
        if reasons:
            review.append({**row, "review_reasons": reasons})
        else:
            datasets.setdefault(club, []).append(row)

    def write_lines(path, rows):
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    for club, rows in datasets.items():
        write_lines(export / f"schlaeger-{club}.jsonl", rows)
    write_lines(export / "zur-pruefung.jsonl", review)
    summary = {"schema": 1, "shots_by_club": {club: len(rows) for club, rows in sorted(datasets.items())},
               "misshits_by_club": {club: sum(row["outcome"] == "misshit" for row in rows)
                                    for club, rows in sorted(datasets.items())},
               "review_count": len(review)}
    (export / "uebersicht.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return export, summary
