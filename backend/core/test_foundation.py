from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
ADMIN_PASSWORD = "fictional-admin-secret"
CHANGED_PASSWORD = "fictional-first-change"


class Client:
    def __init__(self, port, cookie=None):
        self.port = port
        self.cookie = cookie
        self.set_cookie = None

    def request(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        if self.cookie:
            headers["Cookie"] = self.cookie
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(body).encode("utf-8")

        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, "/api/v1" + path, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            self.set_cookie = response.getheader("Set-Cookie")
            if self.set_cookie:
                session = SimpleCookie(self.set_cookie)["tongke_session"]
                self.cookie = f"tongke_session={session.value}" if session.value else None
            return response.status, json.loads(raw) if raw else None
        finally:
            connection.close()


class FoundationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix=".t01-test-", dir=Path(__file__).resolve().parent)
        self.addCleanup(temporary.cleanup)
        self.data_dir = Path(temporary.name).resolve()
        self.assertTrue(self.data_dir.is_relative_to(ROOT))
        self.command = [sys.executable, "-X", "utf8", "-B", "-m", "backend.core", "--data-dir", str(self.data_dir)]
        self.assertEqual(self.init_admin().returncode, 0)
        self.start_server()
        self.addCleanup(self.stop_server)
        self.admin = Client(self.port)
        self.login(self.admin, "admin", ADMIN_PASSWORD)

    def init_admin(self):
        return subprocess.run(
            [*self.command, "init-admin", "--login", "admin", "--name", "Administrator",
             "--password-stdin"],
            input=ADMIN_PASSWORD + "\n", capture_output=True, text=True, encoding="utf-8",
            timeout=12, cwd=ROOT,
        )

    def start_server(self):
        log_path = self.data_dir / "server.log"
        with log_path.open("wb") as log:
            self.server = subprocess.Popen(
                [*self.command, "serve", "--port", "0", "--insecure-local-cookie"],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
            )
        line = self.server.stdout.readline().strip()
        if not line.startswith("Tongke API: "):
            self.stop_server()
            self.fail(log_path.read_text(encoding="utf-8", errors="replace"))
        self.port = urlsplit(line.removeprefix("Tongke API: ")).port

    def stop_server(self):
        if self.server.poll() is None:
            self.server.terminate()
            self.server.wait(timeout=10)
        self.server.stdout.close()

    def expect(self, client, method, path, status, body=None, *, code=None, headers=None):
        actual_status, data = client.request(method, path, body, headers)
        self.assertEqual(actual_status, status, f"{method} {path}: {actual_status}")
        if code:
            self.assertEqual(data["error"]["code"], code)
        return data

    def login(self, client, name, secret):
        return self.expect(client, "POST", "/auth/login", 200, {"login": name, "password": secret})["user"]

    def change_password(self, client, temporary):
        user = self.expect(client, "POST", "/auth/change-password", 200, {
            "current_password": temporary, "new_password": CHANGED_PASSWORD,
        })["user"]
        self.assertFalse(user["must_change_password"])

    def create_teacher(self, name, limit=1):
        return self.expect(self.admin, "POST", "/admin/teachers", 201, self.teacher_body(name, limit))

    @staticmethod
    def teacher_body(name, limit=1):
        return {"login": name, "display_name": name, "student_limit": limit, "storage_limit_bytes": 10}

    def teacher(self, name, limit=1):
        info = self.create_teacher(name, limit)
        client = Client(self.port)
        temporary = info["temporary_password"]
        self.login(client, name, temporary)
        self.change_password(client, temporary)
        return client, info["teacher"]["id"]

    def make_class(self, client, name):
        return self.expect(client, "POST", "/classes", 201, {"name": name})["classroom"]["id"]

    def make_group(self, client, class_id, name):
        return self.expect(client, "POST", f"/classes/{class_id}/groups", 201, {"name": name})["group"]["id"]

    @staticmethod
    def student_body(name, group_id):
        return {"login": name, "display_name": name, "group_id": group_id}

    def test_sessions_password_rotation_and_disable(self):
        health = self.expect(Client(self.port), "GET", "/health", 200)
        self.assertEqual(health["status"], "ok")
        self.assertRegex(health["server_now"], r"^\d{4}-\d{2}-\d{2}T.+Z$")
        duplicate = self.init_admin()
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("CONFLICT", duplicate.stderr)

        info = self.create_teacher("Teacher.01")
        teacher = Client(self.port)
        first_secret = info["temporary_password"]
        identity = self.login(teacher, " TEACHER.01 ", first_secret)
        self.assertTrue(identity["must_change_password"])
        self.assertEqual(identity["login"], "teacher.01")
        for attribute in ("HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=43200"):
            self.assertIn(attribute, teacher.set_cookie)
        stale = Client(self.port, teacher.cookie)
        self.expect(teacher, "GET", "/auth/me", 200)
        self.expect(teacher, "POST", "/classes", 403, {"name": "A"}, code="PASSWORD_CHANGE_REQUIRED")
        self.change_password(teacher, first_secret)
        self.expect(stale, "GET", "/auth/me", 401, code="AUTH_REQUIRED")
        self.expect(Client(self.port), "POST", "/auth/login", 401, {
            "login": "teacher.01", "password": first_secret,
        }, code="INVALID_CREDENTIALS")

        with closing(sqlite3.connect(self.data_dir / "tongke.sqlite3")) as db:
            password_hash = db.execute(
                "SELECT password_hash FROM accounts WHERE id = ?", (identity["id"],),
            ).fetchone()[0]
            self.assertRegex(password_hash, r"^scrypt\$[0-9a-f]{32}\$[0-9a-f]{64}$")
            self.assertNotIn(CHANGED_PASSWORD, password_hash)
            self.assertNotIn(teacher.cookie.split("=", maxsplit=1)[1],
                             {row[0] for row in db.execute("SELECT token_hash FROM sessions")})

        self.expect(teacher, "GET", "/admin/teachers", 403, code="FORBIDDEN")
        self.expect(teacher, "POST", "/classes", 403, {"name": "A"}, code="ORIGIN_FORBIDDEN",
                    headers={"Origin": "https://different.invalid"})
        self.expect(teacher, "POST", "/classes", 415, {"name": "A"}, code="UNSUPPORTED_MEDIA_TYPE",
                    headers={"Content-Type": "text/plain"})
        self.expect(teacher, "POST", "/classes", 201, {"name": "A"},
                    headers={"Origin": f"http://127.0.0.1:{self.port}", "Sec-Fetch-Site": "same-origin"})

        path = f"/admin/teachers/{identity['id']}"
        self.expect(self.admin, "PATCH", path, 200, {"active": False})
        self.expect(teacher, "GET", "/auth/me", 401, code="AUTH_REQUIRED")
        self.expect(teacher, "POST", "/auth/login", 401, {
            "login": "teacher.01", "password": CHANGED_PASSWORD,
        }, code="INVALID_CREDENTIALS")
        self.expect(self.admin, "PATCH", path, 200, {"active": True})
        self.expect(teacher, "GET", "/auth/me", 401, code="AUTH_REQUIRED")
        self.login(teacher, "teacher.01", CHANGED_PASSWORD)

        original_cookie = teacher.cookie
        self.stop_server()
        self.start_server()
        teacher.port = self.port
        self.expect(teacher, "GET", "/classes", 200)
        self.expect(teacher, "POST", "/auth/logout", 204, {})
        self.expect(teacher, "POST", "/auth/logout", 204, {})
        self.expect(Client(self.port, original_cookie), "GET", "/auth/me", 401, code="AUTH_REQUIRED")

    def test_password_length_boundaries(self):
        # Exercise the API so validation, hashing and rotation stay consistent.
        current = ADMIN_PASSWORD
        stale_cookie = self.admin.cookie
        for accepted in ("Eight!42", "x" * 128):
            for rejected in ("x" * 7, "x" * 129):
                self.expect(self.admin, "POST", "/auth/change-password", 400, {
                    "current_password": current, "new_password": rejected,
                }, code="VALIDATION_ERROR")
            self.expect(self.admin, "POST", "/auth/change-password", 200, {
                "current_password": current, "new_password": accepted,
            })
            self.expect(Client(self.port, stale_cookie), "GET", "/auth/me", 401,
                        code="AUTH_REQUIRED")
            self.expect(Client(self.port), "POST", "/auth/login", 401, {
                "login": "admin", "password": current,
            }, code="INVALID_CREDENTIALS")
            self.login(Client(self.port), "admin", accepted)
            current = accepted
            stale_cookie = self.admin.cookie

    def test_role_class_group_and_invitation_scope(self):
        owner, owner_id = self.teacher("owner", limit=3)
        collaborator, collaborator_id = self.teacher("colleague")
        outsider, outsider_id = self.teacher("outsider")
        first = self.make_class(owner, "第一班")
        second = self.make_class(outsider, "第二班")
        first_group = self.make_group(owner, first, "调查组")
        self.make_group(owner, first, "另一组")
        outside_group = self.make_group(outsider, second, "外班组")
        class_path = f"/classes/{first}"
        self.expect(owner, "POST", class_path + "/groups", 409, {"name": "调查组"},
                    code="DUPLICATE_GROUP")
        self.expect(owner, "POST", class_path + "/students", 404,
                    self.student_body("invalid.group", outside_group), code="NOT_FOUND")
        self.expect(self.admin, "GET", class_path, 403, code="FORBIDDEN")
        self.expect(outsider, "GET", class_path, 404, code="NOT_FOUND")

        record = self.expect(owner, "POST", class_path + "/students", 201,
                             self.student_body("student.01", first_group))
        student_info = record["student"]
        self.assertEqual((student_info["group_id"], student_info["class_id"], student_info["created_by"]),
                         (first_group, first, owner_id))
        self.expect(owner, "POST", class_path + "/students", 409,
                    self.student_body("COLLEAGUE", first_group), code="DUPLICATE_LOGIN")
        student = Client(self.port)
        self.login(student, "student.01", record["temporary_password"])
        self.change_password(student, record["temporary_password"])
        classes = self.expect(student, "GET", "/classes", 200)
        self.assertEqual([(c["id"], c["membership"]) for c in classes["items"]], [(first, "student")])
        groups = self.expect(student, "GET", class_path + "/groups", 200)
        self.assertEqual([g["id"] for g in groups["items"]], [first_group])
        self.expect(student, "GET", f"/classes/{second}/groups", 404, code="NOT_FOUND")
        self.expect(student, "GET", class_path + "/students", 403, code="FORBIDDEN")
        self.expect(student, "POST", "/classes", 403, {"name": "Forbidden"}, code="FORBIDDEN")

        candidate_path = class_path + "/invite-candidates"
        candidates = self.expect(owner, "GET", candidate_path + "?q=COLLEA", 200)
        self.assertEqual([candidate["id"] for candidate in candidates["items"]], [collaborator_id])
        self.expect(self.admin, "PATCH", f"/admin/teachers/{outsider_id}", 200, {"active": False})
        candidates = self.expect(owner, "GET", candidate_path, 200)
        self.assertEqual([candidate["id"] for candidate in candidates["items"]], [collaborator_id])
        invite_body = {"teacher_id": collaborator_id}
        invites_path = class_path + "/invitations"
        self.expect(owner, "POST", invites_path, 404, {"teacher_id": outsider_id}, code="NOT_FOUND")
        self.expect(owner, "POST", invites_path, 404, {"teacher_id": student_info["id"]}, code="NOT_FOUND")
        invitation = self.expect(owner, "POST", invites_path, 201, invite_body)["invitation"]
        self.assertEqual(self.expect(owner, "POST", invites_path, 200, invite_body)["invitation"],
                         invitation)
        self.expect(collaborator, "GET", class_path, 404, code="NOT_FOUND")
        received = self.expect(collaborator, "GET", "/classes/invitations?status=pending", 200)
        self.assertEqual(received["items"], [invitation])
        accept_path = f"/classes/invitations/{invitation['id']}/accept"
        self.expect(owner, "POST", accept_path, 404, {}, code="NOT_FOUND")
        self.expect(student, "POST", accept_path, 403, {}, code="FORBIDDEN")

        barrier = Barrier(2, timeout=8)

        def accept():
            barrier.wait()
            return Client(self.port, collaborator.cookie).request("POST", accept_path, {})

        with ThreadPoolExecutor(2) as pool:
            results = [pool.submit(accept) for _ in range(2)]
            [(one_status, one), (two_status, two)] = [result.result() for result in results]
        self.assertEqual((one_status, two_status), (200, 200))
        self.assertEqual(one, two)
        self.assertEqual(one["invitation"]["status"], "accepted")
        self.assertIsNotNone(one["invitation"]["accepted_at"])
        members = self.expect(owner, "GET", class_path + "/teachers", 200)
        self.assertEqual({m["id"]: m["membership"] for m in members["items"]}, {
            owner_id: "owner", collaborator_id: "collaborator",
        })
        self.expect(owner, "POST", invites_path, 409, invite_body, code="ALREADY_MEMBER")
        classroom = self.expect(collaborator, "GET", class_path, 200)["classroom"]
        self.assertEqual(classroom["membership"], "collaborator")
        self.expect(collaborator, "POST", class_path + "/groups", 403, {"name": "Forbidden"}, code="FORBIDDEN")
        self.expect(collaborator, "POST", class_path + "/students", 403,
                    self.student_body("forbidden", first_group), code="FORBIDDEN")
        roster = self.expect(collaborator, "GET", class_path + f"/students?group_id={first_group}", 200)
        self.assertEqual(roster["items"], [student_info | {"must_change_password": False}])
        self.expect(collaborator, "GET", class_path + f"/students?group_id={outside_group}", 404, code="NOT_FOUND")

    def test_quota_boundaries_and_concurrent_student_creation(self):
        limit_path = "/admin/teacher-limit"
        self.expect(self.admin, "PATCH", limit_path, 200, {"teacher_limit": 0})
        self.expect(self.admin, "POST", "/admin/teachers", 409,
                    self.teacher_body("blocked"), code="QUOTA_EXCEEDED")
        self.expect(self.admin, "PATCH", limit_path, 200, {"teacher_limit": 2})
        owner, owner_id = self.teacher("owner")
        self.expect(self.admin, "POST", "/admin/teachers", 409,
                    self.teacher_body(" OWNER "), code="DUPLICATE_LOGIN")
        other = self.create_teacher("other")["teacher"]["id"]
        self.expect(self.admin, "PATCH", f"/admin/teachers/{other}", 200, {"active": False})
        self.expect(self.admin, "POST", "/admin/teachers", 409,
                    self.teacher_body("blocked"), code="QUOTA_EXCEEDED")
        self.expect(self.admin, "PATCH", limit_path, 409, {"teacher_limit": 1}, code="QUOTA_BELOW_USAGE")
        self.expect(self.admin, "PATCH", limit_path, 400, {"teacher_limit": True}, code="VALIDATION_ERROR")
        active = self.expect(self.admin, "GET", "/admin/teachers?active=true&limit=1", 200)
        self.assertEqual((active["total"], active["items"][0]["id"]), (1, owner_id))
        teachers = self.expect(self.admin, "GET", "/admin/teachers?offset=1&limit=1", 200)
        self.assertEqual((teachers["total"], len(teachers["items"])), (2, 1))

        first = self.make_class(owner, "First")
        second = self.make_class(owner, "Second")
        group_one = self.make_group(owner, first, "First group")
        group_two = self.make_group(owner, second, "Second group")
        barrier = Barrier(2, timeout=8)

        def enroll(class_id, group_id, name):
            client = Client(self.port, owner.cookie)
            barrier.wait()
            return client.request("POST", f"/classes/{class_id}/students", self.student_body(name, group_id))

        with ThreadPoolExecutor(2) as pool:
            results = [
                pool.submit(enroll, first, group_one, "student.1"),
                pool.submit(enroll, second, group_two, "student.2"),
            ]
            created, rejected = sorted(result.result() for result in results)
        self.assertEqual(created[0], 201)
        self.assertEqual(rejected, (409, {"error": {
            "code": "QUOTA_EXCEEDED", "message": "已达到额度上限",
            "details": {"quota": "students", "limit": 1, "used": 1},
        }}))
        owner_path = f"/admin/teachers/{owner_id}"
        self.expect(self.admin, "PATCH", owner_path, 409, {"student_limit": 0}, code="QUOTA_BELOW_USAGE")
        self.expect(self.admin, "PATCH", owner_path, 400, {"storage_limit_bytes": -1}, code="VALIDATION_ERROR")
        with closing(sqlite3.connect(self.data_dir / "tongke.sqlite3")) as db, db:
            db.execute("""
                UPDATE teacher_quotas SET storage_used_bytes = 2, storage_reserved_bytes = 3
                WHERE teacher_id = ?
            """, (owner_id,))
        self.expect(self.admin, "PATCH", owner_path, 409, {"storage_limit_bytes": 4}, code="QUOTA_BELOW_USAGE")
        quotas = self.expect(self.admin, "PATCH", owner_path, 200, {"storage_limit_bytes": 5})["teacher"]
        self.assertEqual((quotas["storage_limit_bytes"], quotas["student_count"]), (5, 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
