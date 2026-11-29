from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import socket
import sqlite3
from unittest.mock import patch
import unittest
from urllib.parse import quote

from backend.core.test_foundation import FoundationTests, Client

class LearningTests(FoundationTests):
    def setUp(self):
        super().setUp()
        self.owner, self.owner_id = self.teacher("owner", 8)
        self.other, self.other_id = self.teacher("other")
        self.expect(self.admin, "PATCH", f"/admin/teachers/{self.owner_id}", 200,
                    {"storage_limit_bytes": 100})
        self.class_id = self.make_class(self.owner, "Class")
        self.g1 = self.make_group(self.owner, self.class_id, "One")
        self.g2 = self.make_group(self.owner, self.class_id, "Two")
        invitation = self.expect(self.owner, "POST", f"/classes/{self.class_id}/invitations", 201,
                                 {"teacher_id": self.other_id})["invitation"]
        self.expect(self.other, "POST", f"/classes/invitations/{invitation['id']}/accept", 200, {})
        self.s1, self.s1_id = self.student("s1", self.g1)
        self.s2, self.s2_id = self.student("s2", self.g2)
        self.s3, self.s3_id = self.student("s3", self.g1)

    def student(self, name, group):
        info = self.expect(self.owner, "POST", f"/classes/{self.class_id}/students", 201,
                           self.student_body(name, group))
        client = Client(self.port)
        self.login(client, name, info["temporary_password"])
        self.change_password(client, info["temporary_password"])
        return client, info["student"]["id"]

    def task(self, groups=None, materials=None):
        task = self.expect(self.owner, "POST", "/tasks", 201, {
            "class_id": self.class_id, "title": "Research", "description": "Fictional exercise",
            "due_at": None, "group_ids": groups or [], "material_file_ids": materials or [],
            "rubric": {"dimensions": [{"name": "Evidence", "max_score": 10}]},
        })["task"]
        return task

    def published(self, **kwargs):
        task = self.task(**kwargs)
        return self.expect(self.owner, "POST", f"/tasks/{task['id']}/publish", 200, {})["task"]

    def submission_body(self, task, files=None):
        return {"task_id": task["id"], "title": "My work", "stage": "design", "text": "Evidence",
                "file_ids": files or [], "contributions": []}

    def raw(self, client, method, path, data=None, headers=None, truncated=False):
        headers = dict(headers or {})
        if client.cookie:
            headers["Cookie"] = client.cookie
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, "/api/v1" + path, body=data, headers=headers)
            if truncated:
                connection.sock.shutdown(socket.SHUT_WR)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def upload(self, client, key, data=b"hello", purpose="submission", **kwargs):
        headers = {"Content-Type": "text/plain", "X-File-Name": quote("材料.txt"),
                   "Idempotency-Key": key, **kwargs.pop("headers", {})}
        status, _, raw = self.raw(client, "POST",
                                 f"/files?class_id={self.class_id}&purpose={purpose}",
                                 data, headers, **kwargs)
        return status, json.loads(raw)

    def test_learning_isolation_versions_scores_and_report(self):
        task = self.task()
        self.expect(self.s1, "GET", f"/tasks/{task['id']}", 404)
        changed = self.expect(self.owner, "PATCH", f"/tasks/{task['id']}", 200,
                              {"rubric": {"dimensions": [{"name": "Reasoning", "max_score": 20}]}})["task"]
        self.assertNotEqual(changed["rubric_version_id"], task["rubric_version_id"])
        task = self.expect(self.owner, "POST", f"/tasks/{task['id']}/publish", 200, {})["task"]
        self.expect(self.owner, "PATCH", f"/tasks/{task['id']}", 409, {"title": "Changed"})
        self.expect(self.other, "POST", f"/tasks/{task['id']}/publish", 403, {})
        self.expect(self.s1, "POST", "/submissions", 400, {"task_id": {}},
                    headers={"Idempotency-Key": "malformed"})
        body = self.submission_body(task)
        body["contributions"] = [{"collaborator_ids": [self.s3_id], "stage": "design",
                                  "text": "Research", "file_id": None, "occurred_at": "2026-11-23T00:00:00Z"}]
        headers = {"Idempotency-Key": "submit-one"}
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(Client(self.port, self.s1.cookie).request, "POST", "/submissions", body, headers)
                       for _ in range(2)]
            results = [f.result() for f in futures]
        self.assertEqual([r[0] for r in results], [201, 201])
        self.assertEqual(results[0][1], results[1][1])
        submission = results[0][1]["submission"]
        path = f"/submissions/{submission['id']}"
        self.expect(self.s2, "GET", path, 404)
        self.expect(self.s3, "GET", path, 404)
        self.expect(self.other, "GET", path, 404)
        self.expect(self.s1, "POST", "/submissions", 409, body | {"title": "Different"}, headers=headers)
        bad = self.submission_body(task)
        bad["contributions"] = [body["contributions"][0] | {"collaborator_ids": [self.s2_id]}]
        self.expect(self.s1, "POST", "/submissions", 404, bad, headers={"Idempotency-Key": "bad-contributor"})
        version_body = {key: value for key, value in body.items() if key != "task_id"}
        version_body["text"] = "Revised"
        versions_headers = {"Idempotency-Key": "second-version"}
        first = self.expect(self.s1, "POST", path + "/versions", 201, version_body, headers=versions_headers)
        self.assertEqual(first, self.expect(self.s1, "POST", path + "/versions", 201, version_body,
                                           headers=versions_headers))
        history = self.expect(self.owner, "GET", path, 200)
        self.assertEqual(len(history["versions"]), 2)
        self.assertEqual({v["text"] for v in history["versions"]}, {"Evidence", "Revised"})
        cid = submission["contributions"][0]["id"]
        self.expect(self.other, "PATCH", path + "/contributions/" + cid, 403, {"confirmed": True})
        self.expect(self.owner, "PATCH", path + "/contributions/" + cid, 200, {"confirmed": True})
        grade_path = f"/assessments/{task['id']}/{self.s1_id}"
        grade = {"rubric_version_id": task["rubric_version_id"],
                 "scores": [{"dimension_id": task["rubric"]["dimensions"][0]["id"], "score": 18}],
                 "comment": "Supported conclusion"}
        self.expect(self.other, "PUT", grade_path, 403, grade)
        self.expect(self.owner, "PUT", grade_path, 409, grade | {"rubric_version_id": changed["id"]})
        self.expect(self.owner, "PUT", grade_path, 200, grade)
        self.assertEqual(self.expect(self.s1, "GET", f"/assessments?task_id={task['id']}", 200)["items"], [])
        self.assertEqual(self.expect(self.s1, "GET", f"/assessments?student_id={self.s1_id}", 200)["items"], [])
        report_path = f"/reports?class_id={self.class_id}&task_id={task['id']}"
        self.assertEqual(self.expect(self.owner, "GET", report_path, 200)["report"]["assessments"], [])
        self.expect(self.other, "POST", grade_path + "/publish", 403, {})
        self.expect(self.owner, "POST", grade_path + "/publish", 200, {})
        personal = self.expect(self.s1, "GET", f"/assessments?student_id={self.s1_id}", 200)
        self.assertEqual(personal["items"][0]["total_score"], 18)
        self.assertEqual(self.expect(self.s2, "GET", f"/assessments?task_id={task['id']}", 200)["items"], [])
        self.expect(self.s2, "GET", f"/assessments?student_id={self.s1_id}", 404)
        self.expect(self.other, "GET", report_path, 403)
        self.assertEqual(len(self.expect(self.owner, "GET", report_path, 200)["report"]["assessments"]), 1)
        status, headers, data = self.raw(self.owner, "GET", report_path.replace("/reports?", "/reports/export?"))
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(b"Supported conclusion", data)
        self.expect(self.owner, "POST", f"/tasks/{task['id']}/guidance", 201,
                    {"student_id": self.s1_id, "text": "Check evidence"})
        self.assertEqual(self.expect(self.s2, "GET", f"/tasks/{task['id']}/guidance", 200)["items"], [])
        self.assertEqual(len(self.expect(self.s1, "GET", f"/tasks/{task['id']}/guidance", 200)["items"]), 1)
        limited = self.published(groups=[self.g1])
        self.expect(self.s2, "GET", f"/tasks/{limited['id']}", 404)

    def test_feedback_recipients_revoke_and_exclusion(self):
        task = self.published()
        feedback = self.expect(self.s1, "POST", "/feedback", 201,
                               {"class_id": self.class_id, "text": "PRIVATE-FEELING",
                                "sharing": "private", "recipient_teacher_ids": []})["feedback"]
        path = f"/feedback/{feedback['id']}"
        self.assertEqual(self.expect(self.owner, "GET", "/feedback", 200)["items"], [])
        self.expect(self.owner, "PATCH", path, 404, {"follow_up": "Response"})
        self.expect(self.s2, "PATCH", path, 404, {"sharing": "private", "recipient_teacher_ids": []})
        self.expect(self.s1, "PATCH", path, 200,
                    {"sharing": "selected_teachers", "recipient_teacher_ids": [self.other_id]})
        self.assertEqual(self.expect(self.owner, "GET", "/feedback", 200)["items"], [])
        self.assertEqual(len(self.expect(self.other, "GET", "/feedback", 200)["items"]), 1)
        self.expect(self.other, "PATCH", path, 200, {"follow_up": "I will follow up"})
        self.expect(self.s1, "PATCH", path, 200, {"sharing": "private", "recipient_teacher_ids": []})
        self.assertEqual(self.expect(self.other, "GET", "/feedback", 200)["items"], [])
        self.expect(self.other, "PATCH", path, 404, {"follow_up": "Again"})
        report = self.expect(self.owner, "GET",
                             f"/reports?class_id={self.class_id}&task_id={task['id']}", 200)
        self.assertNotIn("PRIVATE-FEELING", json.dumps(report))

    def test_files_streaming_retry_quota_and_download_scope(self):
        status, uploaded = self.upload(self.s1, "one")
        self.assertEqual(status, 201, uploaded)
        file_id = uploaded["file"]["id"]
        status, replay = self.upload(self.s1, "one")
        self.assertEqual(status, 200)
        self.assertEqual(replay, uploaded)
        self.assertEqual(self.upload(self.s1, "one", b"other")[0], 409)
        self.expect(self.s2, "GET", f"/files/{file_id}", 404)
        self.expect(self.owner, "GET", f"/files/{file_id}", 404)
        task = self.published()
        self.expect(self.s1, "POST", "/submissions", 201, self.submission_body(task, [file_id]),
                    headers={"Idempotency-Key": "file-submission"})
        self.expect(self.owner, "GET", f"/files/{file_id}", 200)
        self.expect(self.other, "GET", f"/files/{file_id}", 404)
        status, headers, raw = self.raw(self.owner, "GET", f"/files/{file_id}/content")
        self.assertEqual((status, raw), (200, b"hello"))
        self.assertIn("inline", headers["Content-Disposition"])
        status, headers, raw = self.raw(self.owner, "GET", f"/files/{file_id}/content?download=1",
                                        headers={"Range": "bytes=1-3"})
        self.assertEqual((status, raw), (206, b"ell"))
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(self.raw(self.owner, "GET", f"/files/{file_id}/content",
                                  headers={"Range": "bytes=99-100"})[0], 416)
        self.assertEqual(self.raw(Client(self.port), "GET", f"/files/{file_id}/content")[0], 401)
        self.assertEqual(self.upload(self.s1, "partial", b"ab", headers={"Content-Length": "5"},
                                     truncated=True)[0], 400)
        self.assertEqual(self.upload(self.s1, "partial", b"abcde")[0], 201)
        self.expect(self.admin, "PATCH", f"/admin/teachers/{self.owner_id}", 200,
                    {"storage_limit_bytes": 15})
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda key: self.upload(self.s1, key), ("quota-a", "quota-b")))
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        quota = self.expect(self.admin, "GET", "/admin/teachers", 200)["items"]
        quota = next(t for t in quota if t["id"] == self.owner_id)
        self.assertEqual((quota["storage_used_bytes"], quota["storage_reserved_bytes"]), (15, 0))
        self.stop_server()
        self.start_server()
        for client in (self.admin, self.owner, self.other, self.s1, self.s2, self.s3):
            client.port = self.port
        self.assertEqual(self.upload(self.s1, "one")[0], 200)
        self.assertEqual(self.raw(self.owner, "GET", f"/files/{file_id}/content")[2], b"hello")

    def test_material_assignment_and_cross_class_references(self):
        status, uploaded = self.upload(self.owner, "material", b"doc", purpose="material")
        self.assertEqual(status, 201)
        identifier = uploaded["file"]["id"]
        task = self.task(groups=[self.g1], materials=[identifier])
        self.expect(self.s1, "GET", f"/files/{identifier}", 404)
        self.expect(self.owner, "POST", f"/tasks/{task['id']}/publish", 200, {})
        self.expect(self.s1, "GET", f"/files/{identifier}", 200)
        self.expect(self.s2, "GET", f"/files/{identifier}", 404)
        self.assertEqual(self.raw(self.s1, "GET", f"/files/{identifier}/content")[2], b"doc")
        body = self.submission_body(task, [identifier])
        self.expect(self.s1, "POST", "/submissions", 404, body,
                    headers={"Idempotency-Key": "wrong-purpose"})
        outside = self.make_class(self.other, "Outside")
        outside_group = self.make_group(self.other, outside, "Outside group")
        info = self.expect(self.other, "POST", f"/classes/{outside}/students", 201,
                           self.student_body("outside.student", outside_group))
        student = Client(self.port)
        self.login(student, "outside.student", info["temporary_password"])
        self.change_password(student, info["temporary_password"])
        self.expect(student, "GET", f"/tasks/{task['id']}", 404)
        self.expect(student, "GET", f"/tasks?class_id={self.class_id}", 404)
        self.expect(student, "GET", f"/files/{identifier}", 404)
        self.expect(self.s1, "POST", "/feedback", 404,
                    {"class_id": self.class_id, "text": "Wrong recipient", "sharing": "selected_teachers",
                     "recipient_teacher_ids": [info["student"]["id"]]})

    def test_upload_disk_failure_and_stale_reservation_recovery(self):
        from backend.core.app import create_app
        from backend.files import service
        app = create_app(self.data_dir, secure_cookie=False)
        def dispatch(key, stream=None):
            environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/v1/files",
                       "QUERY_STRING": f"class_id={self.class_id}&purpose=submission",
                       "wsgi.input": stream if stream is not None else io.BytesIO(b"hello"), "CONTENT_LENGTH": "5", "CONTENT_TYPE": "text/plain",
                       "HTTP_X_FILE_NAME": "test.txt", "HTTP_IDEMPOTENCY_KEY": key,
                       "HTTP_COOKIE": self.s1.cookie, "wsgi.url_scheme": "http"}
            return app.dispatch(environ)
        with patch.object(service.os, "replace", side_effect=OSError("synthetic disk failure")):
            with self.assertRaises(OSError):
                dispatch("disk")
        with app.database.transaction() as db:
            quota = db.execute("SELECT * FROM teacher_quotas WHERE teacher_id=?", (self.owner_id,)).fetchone()
            self.assertEqual((quota["storage_reserved_bytes"], quota["storage_used_bytes"]), (0, 0))
        self.assertEqual(dispatch("disk").status, 201)
        with app.database.transaction(write=True) as db:
            row = db.execute("SELECT * FROM stored_files WHERE key='disk'").fetchone()
            db.execute("UPDATE stored_files SET status='uploading',lease_until=0 WHERE id=?", (row["id"],))
            db.execute("UPDATE teacher_quotas SET storage_used_bytes=0,storage_reserved_bytes=5 WHERE teacher_id=?",
                       (self.owner_id,))
        service.recover(app.database)
        with app.database.transaction() as db:
            row = db.execute("SELECT * FROM teacher_quotas WHERE teacher_id=?", (self.owner_id,)).fetchone()
            self.assertEqual((row["storage_reserved_bytes"], row["storage_used_bytes"]), (0, 0))
        self.assertEqual(dispatch("disk").status, 201)
        class DelayedStream(io.BytesIO):
            def read(inner, size):
                with app.database.transaction(write=True) as db:
                    db.execute("UPDATE stored_files SET lease_until=0 WHERE key='overlap'")
                self.assertEqual(dispatch("overlap").status, 201)
                return super(DelayedStream, inner).read(size)
        from backend.core.http import ApiError
        with self.assertRaises(ApiError) as failure:
            dispatch("overlap", DelayedStream(b"hello"))
        self.assertEqual(failure.exception.status, 409)
        with app.database.transaction() as db:
            row = db.execute("SELECT * FROM stored_files WHERE key='overlap'").fetchone()
            self.assertEqual(row["status"], "ready")
            self.assertEqual(service.path_for(app.database, row["id"]).read_bytes(), b"hello")
            quota = db.execute("SELECT * FROM teacher_quotas WHERE teacher_id=?", (self.owner_id,)).fetchone()
            self.assertEqual((quota["storage_used_bytes"], quota["storage_reserved_bytes"]), (10, 0))

if __name__ == "__main__":
    suite = unittest.TestSuite(LearningTests(name) for name in (
        "test_learning_isolation_versions_scores_and_report",
        "test_feedback_recipients_revoke_and_exclusion",
        "test_files_streaming_retry_quota_and_download_scope",
        "test_upload_disk_failure_and_stale_reservation_recovery",
        "test_material_assignment_and_cross_class_references"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
