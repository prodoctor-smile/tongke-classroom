from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import sys
from unittest.mock import patch
from uuid import uuid4
import wave
from wsgiref.simple_server import WSGIRequestHandler, make_server

from backend.capture import lifecycle as life
from backend.core import test_foundation as foundation
from backend.core.__main__ import LocalServer
from backend.core.app import create_app


class CaptureScenario(foundation.FoundationTests):
    def setUp(self):
        tmp = TemporaryDirectory(prefix=".t04-test-", dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.data_dir = Path(tmp.name).resolve()
        self.command = [sys.executable, "-X", "utf8", "-B", "-m", "backend.core",
                        "--data-dir", str(self.data_dir)]
        initialized = self.init_admin()
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        self.start_server()
        self.addCleanup(self.stop_server)
        self.admin = foundation.Client(self.port)
        self.login(self.admin, "admin", foundation.ADMIN_PASSWORD)
        self.owner, self.owner_id = self.teacher("fictional.owner", 8)
        self.other, self.other_id = self.teacher("fictional.collaborator")
        self.class_id = self.make_class(self.owner, "Fictional classroom")
        self.g1 = self.make_group(self.owner, self.class_id, "Fictional group one")
        self.g2 = self.make_group(self.owner, self.class_id, "Fictional group two")
        invitation = self.expect(self.owner, "POST", f"/classes/{self.class_id}/invitations", 201,
                                 {"teacher_id": self.other_id})["invitation"]
        self.expect(self.other, "POST", f"/classes/invitations/{invitation['id']}/accept", 200, {})
        self.s1, self.s1_id = self.student("fictional.one", self.g1)
        self.s2, self.s2_id = self.student("fictional.two", self.g2)
        self.recorder_id = str(uuid4())
        self.expect(self.admin, "PATCH", f"/admin/teachers/{self.owner_id}", 200,
                    {"storage_limit_bytes": 100_000})

    def student(self, name, group):
        info = self.expect(self.owner, "POST", f"/classes/{self.class_id}/students", 201,
                           self.student_body(name, group))
        client = foundation.Client(self.port)
        self.login(client, name, info["temporary_password"])
        self.change_password(client, info["temporary_password"])
        return client, info["student"]["id"]

    def create_session(self, start, end, *, auto_start=True, groups=None, mode="audio", task_id=None):
        return self.expect(self.owner, "POST", "/sessions", 201, {
            "class_id": self.class_id, "task_id": task_id,
            "scheduled_start_at": self.at(start), "scheduled_end_at": self.at(end),
            "time_zone": "Asia/Shanghai", "mode": mode, "auto_start": auto_start,
            "group_ids": groups or [self.g1, self.g2],
        })["session"]

    def status(self, sid, device, upload="idle", *, client=None, group=None, expected=200, **more):
        return self.expect(client or self.s1, "PUT", f"/sessions/{sid}/groups/{group or self.g1}/status", expected,
                           {"device_status": device, "upload_status": upload, "error_code": None,
                            "recorder_id": self.recorder_id} | more)

    def give_permission(self, sid):
        self.status(sid, "ready")
        return self.status(sid, "recording")["group_status"]["recording_started_at"]

    def raw(self, client, method, path, *, data=None, headers=None):
        headers = {"Cookie": client.cookie} | (headers or {})
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=10)) as connection:
            connection.request(method, "/api/v1" + path, body=data, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def media_headers(self, start, end):
        return {"Content-Type": "audio/wav", "X-Start-Ms": str(start), "X-End-Ms": str(end),
                "X-Recorder-Id": self.recorder_id}

    def upload(self, sid, index, start, end, data, *, expected=201, client=None, group=None, headers=None):
        path = f"/sessions/{sid}/groups/{group or self.g1}/segments/{index}"
        status, _, raw = self.raw(client or self.s1, "PUT", path, data=data,
                                  headers=self.media_headers(start, end) | (headers or {}))
        parsed = json.loads(raw)
        self.assertEqual(status, expected, parsed)
        return parsed

    def quota(self):
        for teacher in self.expect(self.admin, "GET", "/admin/teachers", 200)["items"]:
            if teacher["id"] == self.owner_id:
                return teacher["storage_used_bytes"], teacher["storage_reserved_bytes"]
        self.fail("Test teacher not found")

    @staticmethod
    def tone():
        output = io.BytesIO()
        with wave.open(output, "wb") as wavefile:
            wavefile.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
            wavefile.writeframes(bytes(range(128)) * 4)
        return output.getvalue()


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


class ControlledScenario(CaptureScenario):
    base = datetime(2026, 11, 23, 1, tzinfo=timezone.utc)

    def setUp(self):
        self.clock = 0
        clock = patch.object(life, "utc_now", lambda: self.at(self.clock))
        clock.start()
        self.addCleanup(clock.stop)
        super().setUp()

    def at(self, offset):
        return life.format_time(self.base + timedelta(seconds=offset))

    def start_server(self):
        self.app = create_app(self.data_dir, secure_cookie=False)
        self.server = make_server("127.0.0.1", 0, self.app, server_class=LocalServer,
                                  handler_class=QuietHandler)
        self.port = self.server.server_port
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
