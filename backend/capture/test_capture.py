from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import socket
import json
from time import monotonic, sleep
from uuid import uuid4

from backend.capture import ingest
from backend.core.test_foundation import Client

from .fixtures import ControlledScenario


class CaptureTests(ControlledScenario):
    def test_p3_capture_and_offline_resume(self):
        sid = self.create_session(10, 50)["id"]
        path = f"/sessions/{sid}"
        group_path = f"{path}/groups/{self.g1}"
        self.assertEqual(self.expect(self.s1, "GET", path, 200)["session"]["status"], "scheduled")
        self.assertEqual(self.status(sid, "recording", expected=409)["error"]["details"]["reason"],
                         "SESSION_NOT_RUNNING")
        self.status(sid, "ready")
        self.status(sid, "denied", client=self.s2, group=self.g2, error_code="PERMISSION_DENIED")
        before = self.expect(self.owner, "GET", path, 200)["session"]["group_statuses"]
        self.assertTrue(any(g["device_status"] == "denied" for g in before))
        self.clock = 10
        running = self.expect(self.s1, "GET", path, 200)
        self.assertEqual(running["server_now"], self.at(10))
        self.assertEqual(running["session"]["status"], "running")
        self.assertEqual(running["session"]["started_at"], self.at(10))
        self.assertEqual([g["group_id"] for g in running["session"]["group_statuses"]], [self.g1])
        self.expect(self.other, "GET", path, 200)
        self.expect(self.other, "POST", path + "/end", 403, {})
        self.expect(self.s2, "PUT", group_path + "/status", 404,
                    {"device_status": "ready", "upload_status": "idle"})
        self.clock = 11
        self.assertEqual(self.status(sid, "recording")["group_status"]["recording_started_at"], self.at(11))
        self.assertEqual(self.status(sid, "recording", expected=409, recorder_id=str(uuid4()))
                         ["error"]["details"]["reason"], "RECORDER_CONFLICT")
        self.assertEqual(self.status(sid, "recording", client=self.s2, group=self.g2, expected=409)
                         ["error"]["details"]["reason"], "DEVICE_NOT_READY")
        self.clock = 19
        wav = self.tone()
        parts = (wav[:150], wav[150:300], wav[300:])
        self.upload(sid, 0, 500, 4000, parts[0], expected=409)
        first = self.upload(sid, 0, 1000, 4000, parts[0])["segment"]
        self.assertEqual(self.upload(sid, 0, 1000, 4000, parts[0], expected=200)["segment"], first)
        self.upload(sid, 0, 1000, 4000, b"A" * len(parts[0]), expected=409)
        self.upload(sid, 0, 1000, 4500, parts[0], expected=409)
        self.upload(sid, 1, 4000, 7500, b"Fictional", client=self.s2, expected=404)
        file_path = f'/files/{first["file_id"]}'
        self.expect(self.owner, "GET", file_path, 200)
        self.expect(self.other, "GET", file_path, 404)
        self.expect(self.s2, "GET", file_path, 404)
        self.expect(self.s1, "GET", file_path, 200)
        self.clock = 49
        self.assertTrue(self.expect(self.owner, "GET", path, 200)["session"]["group_statuses"][0]["connection_stale"])
        self.upload(sid, 2, 7000, 10000, parts[2])
        self.clock = 55
        ended = self.expect(self.owner, "GET", path, 200)["session"]
        self.assertEqual((ended["status"], ended["ended_at"]), ("ended", self.at(50)))
        self.assertEqual(ended["supplement_until"], self.at(50 + 86400))
        self.assertEqual(self.expect(self.s1, "GET", f"/sessions?class_id={self.class_id}&status=ended", 200)
                         ["items"][0]["id"], sid)
        self.assertEqual(self.status(sid, "stopped", "complete", final_sequence=2)["group_status"]
                         ["missing_count"], 1)
        self.expect(self.owner, "GET", group_path + "/recording", 409)
        self.upload(sid, 1, 4000, 45000, parts[1], expected=409)
        self.upload(sid, 1, 4000, 7500, parts[1], expected=409)
        self.upload(sid, 1, 4000, 7000, parts[1])
        listing = self.expect(self.s1, "GET", group_path + "/segments", 200)
        self.assertEqual([s["sequence"] for s in listing["items"]], [0, 1, 2])
        self.assertEqual(listing["group_status"]["upload_status"], "complete")
        self.assertEqual(listing["group_status"]["missing_count"], 0)
        self.assertEqual(self.quota(), (len(wav), 0))
        self.assertEqual(self.raw(self.owner, "GET", group_path + "/recording")[2], wav)
        response = self.raw(self.owner, "GET", group_path + "/recording?download=1",
                            headers={"Range": "bytes=140-170"})
        self.assertEqual(response[0], 206)
        self.assertTrue(response[1]["Content-Disposition"].startswith("attachment"))
        self.assertEqual(response[2], wav[140:171])
        self.expect(self.s1, "GET", group_path + "/recording", 403)
        self.expect(self.other, "GET", group_path + "/segments", 403)
        self.clock = 50 + 86401
        self.upload(sid, 0, 1000, 4000, parts[0], expected=200)
        self.assertEqual(self.upload(sid, 3, 10000, 11000, b"x", expected=409)["error"]["details"]["reason"],
                         "SUPPLEMENT_CLOSED")

    def test_p3_interruption_and_grace_expiry_during_upload(self):
        sid = self.create_session(1, 20, auto_start=False)["id"]
        path = f"/sessions/{sid}"
        self.clock = 2
        self.assertEqual(self.expect(self.owner, "GET", path, 200)["session"]["status"], "scheduled")
        started = self.expect(self.owner, "POST", path + "/start", 200, {})["session"]
        self.assertEqual(started["started_at"], self.at(2))
        self.give_permission(sid)
        wav = self.tone()
        self.clock = 8
        endpoint = f"/api/v1{path}/groups/{self.g1}/segments/0"
        self.send_partial(endpoint, wav, truncate=True)
        self.assertEqual(self.quota(), (0, 0))
        self.clock = 9
        ended = self.expect(self.owner, "POST", path + "/end", 200, {})["session"]
        self.assertEqual(ended["ended_at"], self.at(9))
        self.upload(sid, 0, 0, 8000, wav, expected=409)
        self.clock = 86408
        self.send_partial(endpoint, wav, truncate=False)
        self.assertEqual(self.quota(), (0, 0))
        self.assertFalse(any((self.data_dir / "files").iterdir()))
        recorded = self.expect(self.owner, "GET", path + f"/groups/{self.g1}/segments", 200)
        self.assertEqual(recorded["total"], 0)
        self.assertEqual(recorded["group_status"]["upload_status"], "failed")
        self.assertEqual(recorded["group_status"]["error_code"], "SUPPLEMENT_EXPIRED")

    def send_partial(self, endpoint, wav, *, truncate):
        headers = {"Cookie": self.s1.cookie, "Content-Length": str(len(wav))} | self.media_headers(0, 1000)
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=10)) as connection:
            connection.putrequest("PUT", endpoint)
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders(wav[:10])
            if truncate:
                connection.sock.shutdown(socket.SHUT_WR)
                expected = 400
            else:
                deadline = monotonic() + 5
                while monotonic() < deadline and self.quota()[1] != len(wav):
                    sleep(0.01)
                self.assertEqual(self.quota()[1], len(wav), "P2 reservation was not committed")
                self.clock += 2
                connection.send(wav[10:])
                expected = 409
            result = connection.getresponse()
            self.assertEqual(result.status, expected, result.read())

    def test_p3_concurrent_retry_and_preview_status(self):
        preview = self.create_session(0, 30, mode="preview")
        self.assertFalse(preview["recording_supported"])
        self.status(preview["id"], "ready")
        self.assertEqual(self.status(preview["id"], "recording", expected=409)["error"]["details"]["reason"],
                         "PREVIEW_UNAVAILABLE")
        sid = self.create_session(10, 50)["id"]
        self.clock = 10
        self.give_permission(sid)
        self.clock = 12
        endpoint = f"/sessions/{sid}/groups/{self.g1}/segments/0"
        wav = self.tone()
        with ThreadPoolExecutor(2) as pool:
            pending = [pool.submit(self.raw, self.s1, "PUT", endpoint, data=wav, headers=self.media_headers(0, 1000))
                       for _ in range(2)]
            statuses = sorted(future.result()[0] for future in pending)
        self.assertIn(statuses, ([200, 201], [201, 503]))
        self.upload(sid, 0, 0, 1000, wav, expected=200)
        self.assertEqual(self.quota(), (len(wav), 0))
        status, _, _ = self.raw(self.s1, "POST", f"/files?class_id={self.class_id}&purpose=capture", data=wav,
                                headers={"Content-Type": "audio/wav", "X-File-Name": "direct.wav",
                                         "Idempotency-Key": ingest.FILE_KEY_PREFIX + "reserved"})
        self.assertEqual(status, 400)
        status, _, raw = self.raw(self.s2, "POST", f"/files?class_id={self.class_id}&purpose=capture", data=wav,
                                  headers={"Content-Type": "audio/wav", "X-File-Name": "legacy.wav",
                                           "Idempotency-Key": "legacy-unbound-fictional"})
        self.assertEqual(status, 201)
        unbound = f'/files/{json.loads(raw)["file"]["id"]}'
        self.expect(self.s2, "GET", unbound, 200)
        self.expect(self.owner, "GET", unbound, 404)
        self.assertEqual(self.expect(self.s1, "GET", endpoint.rsplit("/", 1)[0], 200)["total"], 1)
        self.expect(Client(self.port), "GET", f"/sessions/{sid}", 401)
