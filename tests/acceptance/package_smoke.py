"""Verify the released ZIP using a clean instance and fictional work from two groups."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from secrets import token_urlsafe
import shutil
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
import wave
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ops.demo import Client


def command(root, *args, status=0):
    result = subprocess.run([sys.executable, "-X", "utf8", "-B", "-m", *args], cwd=root,
                            text=True, encoding="utf-8", capture_output=True, timeout=45)
    assert result.returncode == status, result.stderr
    return result.stdout


def unpack(archive, project):
    with ZipFile(archive) as bundle:
        manifest = dict(line.split("  ", 1)[::-1] for line in
                        bundle.read("SHA256SUMS.txt").decode("utf-8").splitlines())
        assert set(bundle.namelist()) == set(manifest) | {"SHA256SUMS.txt"}
        for name, digest in manifest.items():
            data = bundle.read(name)
            assert sha256(data).hexdigest() == digest, name
            assert (project / name).resolve().is_relative_to(project)
        bundle.extractall(project)


def make_certificate(root, openssl):
    cert, key = root / "local-cert.pem", root / "local-key.pem"
    result = subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                             "-keyout", str(key), "-out", str(cert), "-days", "2",
                             "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1"],
                            cwd=root, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    return cert, key


@contextmanager
def server(project, root, label, data, certificate=None):
    config = json.loads((project / "ops/local.example.json").read_text(encoding="utf-8"))
    config |= {"data_dir": str(data), "port": 0, "log_file": str(root / f"{label}.log")}
    if certificate:
        config |= {"tls_certificate": str(certificate[0]), "tls_private_key": str(certificate[1])}
    config_path = root / f"{label}.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = root / f"{label}.out"
    with output.open("wb") as pipe, subprocess.Popen(
        [sys.executable, "-X", "utf8", "-B", "-m", "ops.serve", "--config", str(config_path)],
        cwd=project, stdout=pipe, stderr=pipe,
    ) as process:
        try:
            deadline = monotonic() + 12
            while monotonic() < deadline and process.poll() is None:
                match = re.search(r"Tongke workbench: https?://127\.0\.0\.1:(\d+)/", output.read_text("utf-8"))
                if match:
                    tls = ssl.create_default_context(cafile=str(certificate[0])) if certificate else None
                    yield int(match[1]), tls
                    return
                sleep(0.05)
            raise RuntimeError("Local launcher did not start: " + output.read_text("utf-8"))
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def app_health(client):
    for path in ("/", "/admin.html", "/teacher.html", "/student.html", "/styles.css", "/src/app.js"):
        status, headers, data = client.raw("GET", path)
        assert status == 200 and data and headers.get("X-Request-Id"), path
    assert client.api("GET", "/health", 200)["status"] == "ok"
    for path in ("/ops/local.example.json", "/var/tongke-data/tongke.sqlite3", "/SHA256SUMS.txt"):
        assert client.raw("GET", path)[0] == 404, path


def authenticate(connection, accounts):
    port, tls = connection
    users, clients = {}, {}
    for login, password in list(accounts.items()):
        client = Client(port, tls)
        origin = f"https://127.0.0.1:{port}"
        body = {"login": login, "password": password}
        status, headers, raw = client.raw("POST", "/api/v1/auth/login", body, {"Origin": origin})
        assert status == 200 and "Secure" in headers["Set-Cookie"]
        client.cookie = headers["Set-Cookie"].split(";", 1)[0]
        user = json.loads(raw)["user"]
        if user["must_change_password"]:
            new_password = token_urlsafe(18)
            client.api("POST", "/auth/change-password", 200, {
                "current_password": password, "new_password": new_password})
            accounts[login] = new_password
        users[login] = user
        clients[login] = client
    return users, clients


def check_quota(admin, port, tls):
    admin.api("PATCH", "/admin/teacher-limit", 200, {"teacher_limit": 4})

    def create(suffix):
        client = Client(port, tls)
        client.cookie = admin.cookie
        return client.raw("POST", "/api/v1/admin/teachers", {
            "login": "quota." + suffix, "display_name": "Fictional quota check",
            "student_limit": 0, "storage_limit_bytes": 0,
        })

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(create, ("one", "two")), key=lambda value: value[0])
    assert [status for status, _, _ in results] == [201, 409]
    assert json.loads(results[1][2])["error"]["code"] == "QUOTA_EXCEEDED"
    count = admin.api("GET", "/admin/teacher-limit", 200)
    assert count["teacher_limit"] == count["teacher_count"] == 4


def download(client, path):
    status, headers, data = client.raw("GET", "/api/v1" + path)
    assert status == 200 and headers["Content-Disposition"].startswith("attachment"), (status, path)
    return data


def submit(student, task, group_label):
    class_id = task["class_id"]
    body = ("fictional-worksheet-" + group_label).encode("ascii")
    headers = {"Content-Type": "text/plain", "X-File-Name": "fictional.txt",
               "Idempotency-Key": "smoke-material-" + group_label}
    path = f"/files?class_id={class_id}&purpose=submission"
    item = student.api("POST", path, 201, body, headers)["file"]
    assert student.api("POST", path, 409, b"different-payload", headers)["error"]["code"] == "CONFLICT"
    assert student.api("POST", path, 200, body, headers)["file"]["id"] == item["id"]
    payload = {"task_id": task["id"], "title": "Fictional work " + group_label,
               "stage": "design", "text": "Synthetic assignment",
               "file_ids": [item["id"]], "contributions": []}
    key = {"Idempotency-Key": "smoke-submission-" + group_label}
    work = student.api("POST", "/submissions", 201, payload, key)["submission"]
    assert student.api("POST", "/submissions", 201, payload, key)["submission"] == work
    file_path = f"/files/{item['id']}/content?download=1"
    assert download(student, file_path) == body
    return work, file_path


def learning(owner, colleague, outsider, first, second, external_student, class_id, students):
    class_path = "/classes/" + class_id
    assert colleague.api("GET", class_path, 200)["classroom"]["membership"] == "collaborator"
    outsider.api("GET", class_path, 404)
    external_student.api("GET", class_path, 404)
    task = owner.api("POST", "/tasks", 201, {
        "class_id": class_id, "title": "Fictional bridges", "description": "P4 test",
        "due_at": None, "group_ids": [], "material_file_ids": [],
        "rubric": {"dimensions": [{"name": "Evidence", "max_score": 10}]},
    })["task"]
    task_id = task["id"]
    owner.api("POST", f"/tasks/{task_id}/publish", 200, {})
    one, file_one = submit(first, task, "one")
    two, file_two = submit(second, task, "two")
    second.api("GET", f"/submissions/{one['id']}", 404)
    second.api("GET", file_one, 404)
    first.api("GET", f"/submissions/{two['id']}", 404)
    outsider.api("GET", f"/tasks/{task_id}", 404)
    external_student.api("GET", f"/tasks/{task_id}", 404)

    query = f"?class_id={class_id}&task_id={task_id}"
    assessment = f"/assessments/{task_id}/{students[0]}"
    payload = {"rubric_version_id": task["rubric_version_id"],
               "scores": [{"dimension_id": task["rubric"]["dimensions"][0]["id"], "score": 8}],
               "comment": "Fictional grade"}
    colleague.api("PUT", assessment, 403, payload)
    owner.api("PUT", assessment, 200, payload)
    assessments = f"/assessments?task_id={task_id}"
    assert first.api("GET", assessments, 200)["items"] == []
    assert owner.api("GET", "/reports" + query, 200)["report"]["assessments"] == []
    owner.api("POST", assessment + "/publish", 200, {})
    assert first.api("GET", assessments, 200)["items"][0]["total_score"] == 8
    assert second.api("GET", assessments, 200)["items"] == []
    second.api("GET", f"/assessments?student_id={students[0]}", 404)

    def leave_feedback(text, recipients):
        first.api("POST", "/feedback", 201, {
            "class_id": class_id, "text": text, "recipient_teacher_ids": recipients,
            "sharing": "selected_teachers" if recipients else "private",
        })

    teachers = first.api("GET", "/feedback/recipients?class_id=" + class_id, 200)["items"]
    owner_id = next(teacher["id"] for teacher in teachers if teacher["id"] ==
                    owner.api("GET", "/auth/me", 200)["user"]["id"])
    private, shared = "private-test-marker", "shared-test-marker"
    leave_feedback(private, [])
    leave_feedback(shared, [owner_id])
    assert {item["text"] for item in first.api("GET", "/feedback", 200)["items"]} == {private, shared}
    assert [item["text"] for item in owner.api("GET", "/feedback", 200)["items"]] == [shared]
    for client in (colleague, outsider, second, external_student):
        assert client.api("GET", "/feedback", 200)["items"] == []
    report = owner.api("GET", "/reports" + query, 200)["report"]
    assert len(report["submissions"]) == 2 and len(report["assessments"]) == 1
    for marker in (private, shared):
        assert marker not in json.dumps(report)
        assert marker.encode() not in download(owner, "/reports/export" + query)
    return task_id, [file_one, file_two], "/reports/export" + query


def wav(sample):
    target = io.BytesIO()
    with wave.open(target, "wb") as audio:
        audio.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes([sample]) * 800)
    return target.getvalue()


def capture(owner, colleague, first, second, class_id, task_id, students):
    now = datetime.now(UTC)
    session = owner.api("POST", "/sessions", 201, {
        "class_id": class_id, "task_id": task_id, "group_ids": [], "time_zone": "UTC",
        "scheduled_start_at": now.isoformat(timespec="milliseconds"),
        "scheduled_end_at": (now + timedelta(minutes=2)).isoformat(timespec="milliseconds"),
        "auto_start": False, "mode": "audio",
    })["session"]
    session_id = session["id"]
    session_path = "/sessions/" + session_id
    groups = [client.api("GET", f"/classes/{class_id}/groups", 200)["items"][0]["id"]
              for client in (first, second)]
    assignments = list(zip((first, second), groups, (110, 145), students, strict=True))
    started = owner.api("POST", session_path + "/start", 200, {})["session"]["started_at"]
    windows = []
    for client, group, sample, student in assignments:
        path = session_path + "/groups/" + group
        recorder_id = str(uuid4())
        body = {"device_status": "ready", "upload_status": "idle", "recorder_id": recorder_id}
        client.api("PUT", path + "/status", 200, body)
        status = client.api("PUT", path + "/status", 200,
                            body | {"device_status": "recording"})["group_status"]
        begin = round((datetime.fromisoformat(status["recording_started_at"])
                     - datetime.fromisoformat(started)).total_seconds() * 1000)
        windows.append((path, recorder_id, begin, sample, client, group, student))
    sleep(0.2)
    destinations = []
    for path, recorder_id, begin, sample, client, _, _ in windows:
        headers = {"Content-Type": "audio/wav", "X-Start-Ms": str(begin),
                   "X-End-Ms": str(begin + 100), "X-Recorder-Id": recorder_id}
        chunk_path = path + "/segments/0"
        raw = wav(sample)
        saved = client.api("PUT", chunk_path, 201, raw, headers)["segment"]
        assert client.api("PUT", chunk_path, 200, raw, headers)["segment"] == saved
        destinations.append(path + "/recording?download=1")
    owner.api("POST", session_path + "/end", 200, {})

    for index, (path, recorder_id, begin, sample, client, group, student) in enumerate(windows):
        other = second if client is first else first
        other.api("GET", path + "/segments", 404)
        colleague.api("GET", destinations[index], 403)
        final = client.api("PUT", path + "/status", 200, {
            "device_status": "stopped", "upload_status": "complete",
            "recorder_id": recorder_id, "final_sequence": 0,
        })
        assert final["group_status"]["upload_status"] == "complete"
        assert download(owner, destinations[index]) == wav(sample)
        assert owner.raw("GET", "/api/v1" + path + "/recording", headers={"Range": "bytes=0-63"})[0] == 206
        query = f"?session_id={session_id}&group_id={group}"
        imported = owner.api("POST", "/transcripts/import", 201, {
            "session_id": session_id, "group_id": group, "source": "manual" if index == 0 else "sample",
            "segments": [{"speaker_key": "Speaker", "start_ms": begin, "end_ms": begin + 100,
                          "text": f"Fictional transcript {sample}"}],
        }, {"Idempotency-Key": f"smoke-transcript-{index}"})["segments"][0]
        assert imported["student_id"] is None
        link = f"/transcripts/speaker-links/{session_id}/{group}/Speaker"
        owner.api("PUT", link, 404, {"student_id": students[1 - index]})
        owner.api("PUT", link, 200, {"student_id": student, "revision": 0})
        owner.api("PATCH", "/transcripts/" + imported["id"], 200, {
            "text": f"Corrected fictional transcript {sample}", "revision": 1})
        export = "/transcripts/export" + query + "&format=json"
        segment = json.loads(download(owner, export))["segments"][0]
        assert segment["student_id"] == student and segment["text"].startswith("Corrected")
        destinations.append(export)
    return destinations


def restored_state(connection, accounts, downloads, expected):
    users, clients = authenticate(connection, accounts)
    owner = clients["demo.teacher.a"]
    first, second = (clients["demo.student." + suffix] for suffix in ("a1", "b1"))
    assert {key: sha256(download(owner, key)).hexdigest() for key in downloads} == expected
    first_id = users["demo.student.a1"]["id"]
    assert first.api("GET", f"/assessments?student_id={first_id}", 200)["items"][0]["total_score"] == 8
    second.api("GET", f"/assessments?student_id={first_id}", 404)
    assert [item["text"] for item in owner.api("GET", "/feedback", 200)["items"]] == ["shared-test-marker"]
    assert not clients["demo.teacher.b"].api("GET", "/feedback", 200)["items"]


def verify(package, openssl, root):
    project = root / "release"
    unpack(package, project)
    data = root / "active"
    output = command(project, "ops.demo", "--data-dir", str(data))
    accounts = dict(line.split("\t", 1) for line in output.splitlines()[1:])
    assert len(accounts) == 9
    command(project, "ops.demo", "--data-dir", str(data), status=1)
    print("PASS package checksums and nine fictional demo accounts; refuses repeat initialization")

    with server(project, root, "http", data) as connection:
        app_health(Client(*connection))
    certificate = make_certificate(root, openssl)
    with server(project, root, "https", data, certificate) as connection:
        anonymous = Client(*connection)
        app_health(anonymous)
        status, headers, _ = anonymous.raw("GET", "/api/v1/auth/me?secret=marker-unused")
        assert status == 401
        request_id = headers["X-Request-Id"]
        users, clients = authenticate(connection, accounts)
        admin, owner, colleague, outsider, first, second, outside_student = (
            clients[name] for name in ("admin", "demo.teacher.a", "demo.teacher.b", "demo.teacher.c",
                                       "demo.student.a1", "demo.student.b1", "demo.student.c1"))
        check_quota(admin, *connection)
        students = tuple(users[f"demo.student.{suffix}"]["id"] for suffix in ("a1", "b1"))
        class_id = owner.api("GET", "/classes", 200)["items"][0]["id"]
        task, files, report = learning(owner, colleague, outsider, first, second, outside_student,
                                       class_id, students)
        archives = capture(owner, colleague, first, second, class_id, task, students)
        downloads = [*files, report, *archives]
        expected = {key: sha256(download(owner, key)).hexdigest() for key in downloads}
        assert len(expected) == 7
        print("PASS same-origin TLS, concurrent teacher quota, two groups submit and record, grade and report scope")
        print("PASS two independent recordings, SHA-256 and Range, source labels, speaker binding and corrections")

    log = (root / "https.log").read_text(encoding="utf-8")
    assert re.search(fr"request_id={request_id} .*area=auth status=401", log)
    for status_code in (201, 409, 200):
        assert f"method=POST area=files status={status_code}" in log
    assert "marker-unused" not in log and "shared-test-marker" not in log
    assert all(password not in log for password in accounts.values())

    batch = root / "backup"
    recovered = root / "recovered"
    command(project, "ops.snapshot", "backup", str(data), str(batch))
    command(project, "ops.snapshot", "restore", str(batch), str(recovered))
    command(project, "ops.snapshot", "restore", str(batch), str(recovered), status=1)
    with server(project, root, "restored", recovered, certificate) as connection:
        restored_state(connection, accounts, downloads, expected)
    print("PASS redacted request correlation, copied SQLite and private files, seven matching SHA-256 after recovery")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--openssl", default=shutil.which("openssl"))
    args = parser.parse_args()
    if not args.openssl:
        parser.error("OpenSSL is required to generate the isolated TLS test certificate")
    with TemporaryDirectory(prefix=".t05-smoke-", dir=Path(__file__).resolve().parent) as temporary:
        verify(args.package.resolve(), args.openssl, Path(temporary).resolve())


if __name__ == "__main__":
    main()
