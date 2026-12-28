"""Receive ring-buffer clips over the GSProTracer camera protocol."""
import json
import logging
import math
import re
import secrets
import socket
import socketserver
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


BALL_TYPES = {"original": "Originalball", "foam": "Luftball"}
CONTROL_PORT = 9300
UPLOAD_PORT = 8090
SHOT_ID = re.compile(r"(r10|test|foam|camera)-[a-f0-9]{32}")
CAMERAS = {"hinten", "seitlich"}
MAX_CLIP_BYTES = 128 * 1024 * 1024
MAX_PREVIEW_BYTES = 2 * 1024 * 1024
STATUS_KEYS = ("device", "fps", "measured_fps", "width", "height", "buffer_s", "temp", "pending", "format", "focus",
               "af", "exposure_ev", "exposure_us", "iso", "club")


def club_code(value):
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    if match := re.fullmatch(r"([1-9])([IWH])", value):
        value = match[2] + match[1]
    return value if re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,15}", value) else None


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def write_json(path, data):
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


class ControlServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ControlHandler(socketserver.StreamRequestHandler):
    def handle(self):
        capture = self.server.capture
        self.request.settimeout(8)
        try:
            while line := self.rfile.readline(8193):
                if len(line) > 8192:
                    return
                message = json.loads(line)
                if not isinstance(message, dict) or not capture.paired(message.get("code")):
                    self.request.sendall(b'{"type":"pairing_error"}\n')
                    return
                capture.update_phone(self.request, message)
        except (OSError, ValueError):
            pass
        finally:
            capture.remove_phone(self.request)


class UploadHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(12)
        super().setup()

    def log_message(self, fmt, *args):
        logging.debug("Phone upload: " + fmt, *args)

    def do_POST(self):
        capture = self.server.capture
        url = urlsplit(self.path)
        if url.path not in ("/api/upload", "/api/preview"):
            self.send_error(404)
            return
        if not capture.paired(self.headers.get("X-Capture-Code")):
            self.send_error(403)
            return
        if url.path == "/api/preview":
            self.receive_preview(capture, url)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_CLIP_BYTES:
                self.send_error(413)
                return
            query = {key: values[0] for key, values in parse_qs(url.query, max_num_fields=16).items()}
            if not capture.upload_slots.acquire(blocking=False):
                self.send_error(503)
                return
            try:
                capture.receive_clip(self.rfile, size, query)
            finally:
                capture.upload_slots.release()
        except (ValueError, KeyError) as error:
            capture.notify(f"Clip abgelehnt: {error}")
            self.send_error(400, str(error))
            return
        except FileNotFoundError:
            capture.notify("Clip abgelehnt: zugehöriger R10-Schlag unbekannt")
            self.send_error(404, "Unknown R10 shot")
            return
        except OSError as error:
            logging.exception("Phone clip could not be stored")
            capture.notify(f"Clip konnte nicht gespeichert werden: {error}")
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def receive_preview(self, capture, url):
        """Live-Bild (JPEG) fuer den Debugger; nur das neueste Bild pro Kamera wird behalten."""
        role = parse_qs(url.query, max_num_fields=4).get("cam", [""])[0]
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if role not in CAMERAS or not 0 < size <= MAX_PREVIEW_BYTES:
            self.send_error(400)
            return
        jpeg = self.rfile.read(size)
        if len(jpeg) != size or not jpeg.startswith(b"\xff\xd8"):
            self.send_error(400)
            return
        with capture.lock:
            capture.previews[role] = (jpeg, time.time())
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


class PhoneCapture:
    def __init__(self, root, code, ball_type, bind="0.0.0.0", control_port=CONTROL_PORT,
                 upload_port=UPLOAD_PORT, notify=None, clip_ready=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.code = code
        self.ball_type = ball_type
        self.trigger_source = "legacy"
        self.training_club = None
        self.phone_clubs = {}
        self.phone_info = {}
        # Meldungen fuer das Ausgabefenster; wird aus Server-Threads aufgerufen
        self.notify = notify or (lambda text: None)
        # Wird nach jedem gespeicherten Clip mit (Schlagordner, Kamera) aufgerufen (Debugger)
        self.clip_ready = clip_ready or (lambda folder, role: None)
        self.previews = {}
        self.phone_status = {}
        self.camera_shots = {}
        self.sensor_clip = self.r10_clip = None  # (Zeit, Schlag) des letzten vom Golfsensor oder R10 angeforderten Clips
        self.lock = threading.Lock()
        self.upload_slots = threading.BoundedSemaphore(4)
        self.phones = {}
        self.last_clip = None
        self.control = ControlServer((bind, control_port), ControlHandler)
        try:
            self.upload = ThreadingHTTPServer((bind, upload_port), UploadHandler)
        except OSError:
            self.control.server_close()
            raise
        for server in (self.control, self.upload):
            server.capture = self
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                             daemon=True).start()

    def paired(self, code):
        return isinstance(code, str) and code.isascii() and secrets.compare_digest(self.code, code)

    @staticmethod
    def send(phone, message):
        phone.sendall((json.dumps(message) + "\n").encode())

    def update_phone(self, phone, message):
        if message.get("type") == "camera_started":
            shot_id = message.get("shot_id", "")
            with self.lock:
                if (self.trigger_source == "camera" and phone in self.phones
                        and isinstance(shot_id, str) and re.fullmatch(r"camera-[a-f0-9]{32}", shot_id)):
                    folder = self.root / shot_id
                    if folder.exists():
                        return
                    folder.mkdir()
                    if self.ball_type == "original":
                        self.notify(f"Kamera hat ausgelöst (Schlag {shot_id[-8:]}), R10-Werte werden 12 s lang zugeordnet")
                    else:
                        self.notify(f"Kamera hat ausgelöst (Luftball, Schlag {shot_id[-8:]})")
                    write_json(folder / "shot.json", {
                        "schema": 1, "id": shot_id, "received_at": utc_now(), "ball_type": self.ball_type,
                        "source": "camera_takeaway", "club": self.current_club(), "reference": None,
                    })
                    now = time.monotonic()
                    self.camera_shots = {key: at for key, at in self.camera_shots.items() if now - at <= 12}
                    self.camera_shots[shot_id] = now
                elif self.trigger_source != "camera":
                    self.notify("Kameraauslösung ignoriert: Aufnahmeauslöser ist nicht „Handykamera“")
            return
        if message.get("type") == "event":
            text = str(message.get("text", ""))[:200].replace("\n", " ")
            role = self.phone_info.get(phone, ("",))[0]
            if text:
                self.notify(f"Handy {role}: {text}".replace("  ", " "))
            return
        role = message.get("role")
        if message.get("type") not in {"hello", "status"} or role not in ("hinten", "seitlich"):
            return
        with self.lock:
            ready = message.get("buffer_s")
            self.phones[phone] = (role, isinstance(ready, (int, float)) and ready >= 1.0)
            self.phone_status[phone] = {key: message[key] for key in STATUS_KEYS if key in message}
            self.phone_status[phone].update(role=role, seen=time.time())
            self.phone_clubs[phone] = club_code(message.get("club"))
            fps = message.get("fps") if isinstance(message.get("fps"), (int, float)) else 0
            info = (role, int(fps), self.phone_clubs[phone])
            if self.phone_info.get(phone) != info:
                self.phone_info[phone] = info
                size = f"{message.get('width', 0)}x{message.get('height', 0)}"
                camera = "Kamera startet" if not fps else f"{int(fps)} fps, {size}" + ("" if fps >= 200 else " ⚠ keine 240 fps")
                self.notify(f"Handy {role} verbunden: {camera}, Schläger {info[2] or 'wie PC'}")
            self.send(phone, {"type": "capture_config", "ball_type": self.ball_type, "trigger_source": self.trigger_source,
                              "upload_port": self.upload.server_port})

    def remove_phone(self, phone):
        with self.lock:
            self.phones.pop(phone, None)
            self.phone_clubs.pop(phone, None)
            self.phone_status.pop(phone, None)
            info = self.phone_info.pop(phone, None)
        if info:
            self.notify(f"Handy {info[0]} getrennt")

    def current_club(self):
        """Am Handy gewaehlter Schlaeger, sonst der Trainingsschlaeger aus den Einstellungen."""
        clubs = [club for club in list(self.phone_clubs.values()) if club]
        return clubs[-1] if clubs else self.training_club

    def status(self):
        with self.lock:
            return len(self.phones), sum(ready for _, ready in self.phones.values()), self.last_clip

    def phone_details(self):
        """Letzter Status jedes verbundenen Handys (fps, Verschluss, ISO, Fokus ...)."""
        with self.lock:
            return [dict(status) for status in self.phone_status.values()]

    def latest_preview(self, role):
        with self.lock:
            return self.previews.get(role)

    def broadcast(self, message, role=None):
        """Nachricht an alle verbundenen Handys (oder nur an die mit dieser Rolle)."""
        with self.lock:
            targets = [phone for phone, (phone_role, _) in self.phones.items() if role in (None, phone_role)]
            for phone in targets:
                try:
                    self.send(phone, message)
                except OSError:
                    self.phones.pop(phone, None)
        return len(targets)

    def request_preview(self):
        """Handys schicken danach ca. 5 s lang Live-Bilder (etwa 5 pro Sekunde)."""
        return self.broadcast({"type": "preview", "upload_port": self.upload.server_port})

    def send_focus(self, role, x=0.5, y=0.5, auto=False):
        """Fokus fest auf Punkt (x, y relativ zum Live-Bild) oder zurueck auf Autofokus."""
        return self.broadcast({"type": "focus", "cam": role, "x": float(x), "y": float(y), "auto": bool(auto)}, role)

    def trigger_r10(self, ball_data, raw_metrics):
        if self.trigger_source == "camera":
            with self.lock:
                now = time.monotonic()
                self.camera_shots = {key: at for key, at in self.camera_shots.items() if now - at <= 12}
                if len(self.camera_shots) == 1 and self.ball_type == "original":
                    shot_id = self.camera_shots.popitem()[0]
                    path = self.root / shot_id / "shot.json"
                    shot = json.loads(path.read_text(encoding="utf-8"))
                    reference = self.r10_reference(ball_data, raw_metrics)
                    reference["club"] = shot.get("club") or ball_data.club
                    shot.update(reference)
                    shot["reference_match"] = "single_camera_trigger_within_12s"
                    write_json(path, shot)
                    self.notify(f"R10-Werte an Kameraschlag {shot_id[-8:]} angehängt")
                    return shot_id
                if self.ball_type != "original":
                    self.notify("R10-Schlag nicht gespeichert: Luftball eingestellt, die Kamera löst aus")
                elif not self.camera_shots:
                    self.notify("R10-Schlag nicht gespeichert: keine Kameraauslösung in den letzten 12 s")
                else:
                    self.notify("R10-Schlag nicht gespeichert: mehrere Kameraauslösungen, Zuordnung unklar")
                    self.camera_shots.clear()
            return None
        if self.trigger_source == "legacy" and self.ball_type != "original":
            self.notify("R10-Schlag nicht gespeichert: Luftball eingestellt")
            return None
        reference = self.r10_reference(ball_data, raw_metrics)
        with self.lock:
            clip, self.sensor_clip = self.sensor_clip, None
            if clip and time.monotonic() - clip[0] <= 12:  # Der Golfsensor war schneller, sein Clip bekommt die R10-Werte
                path = self.root / clip[1] / "shot.json"
                shot = json.loads(path.read_text(encoding="utf-8"))
                write_json(path, {**shot, **reference, "club": shot.get("club") or reference["club"], "reference_match": "sensor_triggered_clip"})
                self.notify(f"R10-Werte an Sensorschlag {clip[1][-8:]} angehängt")
                return clip[1]
        shot_id = self.request_clip("R10-Schlag", 6.0, {"source": "garmin_r10", "reference_match": "r10_triggered_clip", **reference})
        self.r10_clip = shot_id and (time.monotonic(), shot_id)
        return shot_id

    def trigger_sensor(self, club):
        """Der Golfsensor hat einen Schlag erkannt: kurzen Clip holen, er liefert die Richtung. Rückgabe: Schlag oder None."""
        foam = self.ball_type == "foam"
        if self.trigger_source == "camera":
            if not foam:
                return None
            with self.lock:  # Hat das Handy diesen Schlag schon selbst ausgelöst?
                own = [key for key, at in self.camera_shots.items() if time.monotonic() - at <= 12]
                self.camera_shots.clear()
            if own:
                return own[-1]
        clip, self.r10_clip = self.r10_clip, None
        if clip and time.monotonic() - clip[0] <= 3:  # Der R10 war schneller
            return clip[1]
        shot_id = self.request_clip("Sensorschlag", 4.0 if foam else 2.5, {"source": "golf_sensor", "club": self.current_club() or club, "reference": None})
        self.sensor_clip = shot_id and (time.monotonic(), shot_id)
        return shot_id

    def request_clip(self, name, before, details):
        # Die Kennung beginnt immer mit r10-, etwas anderes nimmt die Kamera-App nicht an
        shot_id = f"r10-{secrets.token_hex(16)}"
        with self.lock:
            phones = [phone for phone, (_, ready) in self.phones.items() if ready]
            if not phones:
                self.notify(f"{name} nicht gespeichert: kein Handy aufnahmebereit")
                return None
            folder = self.root / shot_id
            folder.mkdir()
            write_json(folder / "shot.json", {
                "schema": 1, "id": shot_id, "received_at": utc_now(), "ball_type": self.ball_type, **details})
            message = {"type": "trigger", "shot_id": shot_id, "pre": before, "post": 0.5,
                       "delay": 0.0, "upload_port": self.upload.server_port}
            for phone in phones:
                try:
                    self.send(phone, message)
                except OSError:
                    self.phones.pop(phone, None)
        self.notify(f"{name} {shot_id[-8:]}: Clip bei {len(phones)} Handy(s) angefordert")
        return shot_id

    def r10_reference(self, ball_data, raw_metrics):
        return {
            "club": self.current_club() or ball_data.club, "speed_unit": "mph", "angle_unit": "degrees", "spin_unit": "rpm",
            "reference": json.loads(ball_data.to_json()), "r10_raw": raw_metrics,
            "reference_received_at": utc_now(),
        }

    def receive_clip(self, stream, size, query):
        shot_id, role = query["shot"], query["cam"]
        match = SHOT_ID.fullmatch(shot_id)
        if match is None or role not in CAMERAS:
            raise ValueError("Invalid shot ID or camera role")
        origin = match.group(1)
        folder = self.root / shot_id
        if origin == "r10" and not (folder / "shot.json").is_file():
            raise FileNotFoundError(shot_id)
        metadata = {key: float(query[key]) for key in ("dur", "trigger", "delay", "fps", "w", "h")}
        metadata["recorded_fps"] = float(query.get("recorded_fps", metadata["fps"]))
        if (not all(math.isfinite(value) for value in metadata.values())
                or not 1 <= metadata["fps"] <= 1000
                or not 1 <= metadata["recorded_fps"] <= 1000
                or not 0 < metadata["dur"] <= 30
                or not 0 <= metadata["trigger"] <= metadata["dur"]
                or not 1 <= metadata["w"] <= 8192 or not 1 <= metadata["h"] <= 8192):
            raise ValueError("Invalid video metadata")
        metadata.update({"cam": role, "device": query.get("device", "")[:120], "received_at": utc_now()})
        for key, cast, upper in (("exp_us", float, 1e6), ("iso", int, 100000)):
            try:
                value = cast(float(query[key]))
            except (KeyError, ValueError):
                continue
            if math.isfinite(value) and 0 < value <= upper:
                metadata[key] = value
        tmp = tempfile.NamedTemporaryFile(dir=self.root, suffix=".part", delete=False)
        temp_path = Path(tmp.name)
        try:
            with tmp:
                header = stream.read(min(size, 12))
                if len(header) != 12 or header[4:8] != b"ftyp":
                    raise ValueError("Expected an MP4 file")
                tmp.write(header)
                remaining = size - len(header)
                while remaining:
                    block = stream.read(min(remaining, 65536))
                    if not block:
                        raise ValueError("Incomplete clip")
                    tmp.write(block)
                    remaining -= len(block)
            with self.lock:
                folder.mkdir(exist_ok=True)
                shot_path = folder / "shot.json"
                if not shot_path.exists():
                    ball_type = "foam" if origin == "foam" else query.get("ball_type")
                    if ball_type not in BALL_TYPES:
                        raise ValueError("Invalid ball type")
                    write_json(shot_path, {
                        "schema": 1, "id": shot_id, "received_at": utc_now(), "ball_type": ball_type,
                        "source": {"camera": "camera_takeaway", "foam": "camera"}.get(origin, "test"),
                        "club": club_code(query.get("club")) or self.current_club(),
                        "reference": None,
                    })
                video_path = folder / f"{role}.mp4"
                if not video_path.exists():
                    write_json(folder / f"{role}.json", metadata)
                    temp_path.replace(video_path)
                    shot = json.loads(shot_path.read_text(encoding='utf-8'))
                    self.last_clip = f"{BALL_TYPES[shot['ball_type']]} · {role} · {shot_id[-8:]}"
                    exposure = f", 1/{1e6 / metadata['exp_us']:.0f} s" if metadata.get("exp_us") else ""
                    fps_warn = "" if metadata["recorded_fps"] >= 200 else " ⚠ keine 240 fps"
                    reference = "mit R10-Werten" if shot.get("reference") else "ohne R10-Werte"
                    self.notify(f"Clip angekommen: {self.last_clip}, {metadata['recorded_fps']:.0f} fps{exposure}, "
                                f"Schläger {shot.get('club') or 'offen'}, {reference}{fps_warn}")
                    stored = True
                else:
                    stored = False
        finally:
            temp_path.unlink(missing_ok=True)
        if stored:
            try:
                self.clip_ready(folder, role)
            except Exception:
                logging.exception("Debugger-Auswertung konnte nicht gestartet werden")

    def close(self):
        for server in (self.control, self.upload):
            server.shutdown()
            server.server_close()
        with self.lock:
            for phone in self.phones:
                try:
                    phone.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.phones.clear()
