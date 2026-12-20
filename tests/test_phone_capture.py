import http.client
import json
import socket
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from src.ball_data import BallData
from src.phone_capture import PhoneCapture
from src.training_export import export_training_data, save_shot_outcome


class PhoneCaptureTest(unittest.TestCase):
    def test_record_reference_and_foam_clip(self):
        code = "42ABCDEF"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = []
            host = PhoneCapture(root, code, "original", "127.0.0.1", 0, 0, notify=events.append)
            self.addCleanup(host.close)
            address = ("127.0.0.1", host.control.server_address[1])

            with socket.create_connection(address, timeout=3) as phone, phone.makefile("rb") as incoming:
                status = {"type": "hello", "code": code, "role": "hinten", "buffer_s": 6, "club": "7i"}
                phone.sendall((json.dumps(status) + "\n").encode())
                self.assertEqual(json.loads(incoming.readline())["ball_type"], "original")

                reference = BallData(club="7I", speed=109, hla=-3, vla=19)
                shot_id = host.trigger_r10(reference, {"ball_metrics": {"ball_speed": 48.7}})
                self.assertEqual(json.loads(incoming.readline())["shot_id"], shot_id)

                sample = Path(__file__).resolve().parents[2] / "tracer/samples/20261118-101835-01/clip.mp4"
                clip = sample.read_bytes() if sample.exists() else b"\x00\x00\x00\x18ftypisom"
                query = {"shot": shot_id, "cam": "hinten", "fps": 240, "w": 1280, "h": 720,
                         "dur": 4.8809, "trigger": 3.6777, "delay": 0, "exp_us": "1000.0", "iso": 800}

                def upload(body, supplied_code=code):
                    with_http = http.client.HTTPConnection("127.0.0.1", host.upload.server_port, timeout=5)
                    try:
                        with_http.request("POST", "/api/upload?" + urlencode(query), body,
                                          {"X-Capture-Code": supplied_code})
                        response = with_http.getresponse()
                        response.read()
                        return response.status
                    finally:
                        with_http.close()

                self.assertEqual(upload(b"", "wrong"), 403)

                def post_preview(body, supplied_code=code, cam="hinten"):
                    connection = http.client.HTTPConnection("127.0.0.1", host.upload.server_port, timeout=5)
                    try:
                        connection.request("POST", "/api/preview?cam=" + cam, body, {"X-Capture-Code": supplied_code})
                        response = connection.getresponse()
                        response.read()
                        return response.status
                    finally:
                        connection.close()

                self.assertEqual(post_preview(b"\xff\xd8jpeg", "wrong"), 403)
                self.assertEqual(post_preview(b"no jpeg"), 400)
                self.assertEqual(post_preview(b"\xff\xd8jpeg", cam="oben"), 400)
                self.assertEqual(post_preview(b"\xff\xd8jpeg"), 200)
                self.assertEqual(host.latest_preview("hinten")[0], b"\xff\xd8jpeg")
                self.assertEqual(host.phone_details()[0]["club"], "7i")
                self.assertEqual(host.request_preview(), 1)
                self.assertEqual(json.loads(incoming.readline())["type"], "preview")
                self.assertEqual(host.send_focus("seitlich", auto=True), 0)
                self.assertEqual(host.send_focus("hinten", 0.25, 0.75), 1)
                self.assertEqual(json.loads(incoming.readline()),
                                 {"type": "focus", "cam": "hinten", "x": 0.25, "y": 0.75, "auto": False})
                ready = []
                host.clip_ready = lambda folder, role: ready.append((folder.name, role))
                self.assertEqual(upload(b"not an mp4 stream"), 400)
                self.assertEqual(upload(clip), 200)
                self.assertEqual(upload(clip), 200)
                shot = json.loads((root / shot_id / "shot.json").read_text(encoding="utf-8"))
                self.assertEqual((shot["ball_type"], shot["reference"]["speed"]), ("original", 109))
                self.assertEqual(shot["club"], "I7")
                self.assertTrue(any(text.startswith("Clip angekommen") for text in events), events)
                self.assertEqual(ready, [(shot_id, "hinten")])
                self.assertTrue(any("angefordert" in text for text in events), events)
                self.assertEqual(shot["r10_raw"]["ball_metrics"]["ball_speed"], 48.7)
                self.assertEqual((root / shot_id / "hinten.mp4").read_bytes(), clip)
                video = json.loads((root / shot_id / "hinten.json").read_text(encoding="utf-8"))
                self.assertEqual((video["exp_us"], video["iso"]), (1000.0, 800))
                self.assertEqual(len(list(root.glob("*.part"))), 0)

                host.ball_type = "foam"
                phone.sendall((json.dumps(status) + "\n").encode())
                self.assertEqual(json.loads(incoming.readline())["ball_type"], "foam")
                self.assertIsNone(host.trigger_r10(reference, {}))
                foam_id = "foam-" + 32 * "a"
                query.update(shot=foam_id, cam="seitlich", ball_type="foam")
                self.assertEqual(upload(clip), 200)
                foam = json.loads((root / foam_id / "shot.json").read_text(encoding="utf-8"))
                self.assertEqual((foam["ball_type"], foam["source"], foam["reference"]), ("foam", "camera", None))

                host.ball_type = "original"
                host.trigger_source = "camera"
                camera_id = "camera-" + 32 * "b"
                event = dict(status, type="camera_started", shot_id=camera_id)
                phone.sendall((json.dumps(event) + "\n" + json.dumps(status) + "\n").encode())
                self.assertEqual(json.loads(incoming.readline())["trigger_source"], "camera")
                self.assertEqual(host.trigger_r10(reference, {}), camera_id)
                query.update(shot=camera_id, cam="hinten", ball_type="original")
                self.assertEqual(upload(clip), 200)
                camera = json.loads((root / camera_id / "shot.json").read_text(encoding="utf-8"))
                self.assertEqual((camera["source"], camera["reference"]["speed"]), ("camera_takeaway", 109))
                exported, summary = export_training_data(root, root)
                self.assertEqual(summary["shots_by_club"], {"I7": 2})
                self.assertEqual(summary["review_count"], 1)
                rows = [json.loads(line) for line in (exported / "schlaeger-I7.jsonl").read_text().splitlines()]
                self.assertEqual({row["shot_id"] for row in rows}, {shot_id, camera_id})
                for row in rows:
                    self.assertEqual(row["label"], "shot")
                    self.assertEqual(row["reference"]["speed"], 109)
                    self.assertIsNone(row["impact_time_seconds"])
                    self.assertEqual((exported / row["videos"][0]["video"]).read_bytes(), clip)
                review = json.loads((exported / "zur-pruefung.jsonl").read_text())
                self.assertIn("missing_r10_reference", review["review_reasons"])
                save_shot_outcome(root / foam_id, "misshit", "7i")
                marked, summary = export_training_data(root, root)
                self.assertEqual(summary["misshits_by_club"], {"I7": 1})
                self.assertEqual(summary["review_count"], 0)
                rows = [json.loads(line) for line in (marked / "schlaeger-I7.jsonl").read_text().splitlines()]
                misshit, = [row for row in rows if row["outcome"] == "misshit"]
                self.assertEqual((misshit["label"], misshit["reference"], misshit["shot_id"]), ("shot", None, foam_id))
                self.assertEqual((marked / misshit["videos"][0]["video"]).read_bytes(), clip)
                save_shot_outcome(root / foam_id, "unmarked")
                _, summary = export_training_data(root, root)
                self.assertEqual(summary["review_count"], 1)


if __name__ == "__main__":
    unittest.main()
