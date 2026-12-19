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
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


BALL_TYPES = {"original": "Originalball", "foam": "Luftball"}
CONTROL_PORT = 9300
UPLOAD_PORT = 8090
SHOT_ID = re.compile(r"(r10|test|foam)-[a-f0-9]{32}")
CAMERAS = {"hinten", "seitlich"}
MAX_CLIP_BYTES = 128 * 1024 * 1024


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
        if url.path != "/api/upload":
            self.send_error(404)
            return
        if not capture.paired(self.headers.get("X-Capture-Code")):
            self.send_error(403)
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
            self.send_error(400, str(error))
            return
        except FileNotFoundError:
            self.send_error(404, "Unknown R10 shot")
            return
        except OSError:
            logging.exception("Phone clip could not be stored")
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


class PhoneCapture:
    def __init__(self, root, code, ball_type, bind="0.0.0.0", control_port=CONTROL_PORT,
                 upload_port=UPLOAD_PORT):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.code = code
        self.ball_type = ball_type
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
        role = message.get("role")
        if message.get("type") not in {"hello", "status"} or role not in ("hinten", "seitlich"):
            return
        with self.lock:
            ready = message.get("buffer_s")
            self.phones[phone] = (role, isinstance(ready, (int, float)) and ready >= 1.0)
            self.send(phone, {"type": "capture_config", "ball_type": self.ball_type,
                              "upload_port": self.upload.server_port})

    def remove_phone(self, phone):
        with self.lock:
            self.phones.pop(phone, None)

    def status(self):
        with self.lock:
            return len(self.phones), sum(ready for _, ready in self.phones.values()), self.last_clip

    def trigger_r10(self, ball_data, raw_metrics):
        if self.ball_type != "original":
            return None
        shot_id = f"r10-{secrets.token_hex(16)}"
        with self.lock:
            phones = [phone for phone, (_, ready) in self.phones.items() if ready]
            if not phones:
                return None
            folder = self.root / shot_id
            folder.mkdir()
            write_json(folder / "shot.json", {
                "schema": 1, "id": shot_id, "received_at": utc_now(), "ball_type": "original",
                "source": "garmin_r10", "club": ball_data.club, "speed_unit": "mph",
                "angle_unit": "degrees", "spin_unit": "rpm",
                "reference": json.loads(ball_data.to_json()),
                "r10_raw": raw_metrics,
            })
            message = {"type": "trigger", "shot_id": shot_id, "pre": 6.0, "post": 0.5,
                       "delay": 0.0, "upload_port": self.upload.server_port}
            for phone in phones:
                try:
                    self.send(phone, message)
                except OSError:
                    self.phones.pop(phone, None)
        return shot_id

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
                        "source": "camera" if origin == "foam" else "test", "reference": None,
                    })
                video_path = folder / f"{role}.mp4"
                if not video_path.exists():
                    write_json(folder / f"{role}.json", metadata)
                    temp_path.replace(video_path)
                    self.last_clip = f"{BALL_TYPES[json.loads(shot_path.read_text(encoding='utf-8'))['ball_type']]} · {role} · {shot_id[-8:]}"
        finally:
            temp_path.unlink(missing_ok=True)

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
