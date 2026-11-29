"""Initialize a new isolated instance with fictional classroom accounts."""
import argparse
from http.client import HTTPConnection, HTTPSConnection
import json
from pathlib import Path
from secrets import token_urlsafe
from threading import Thread
from wsgiref.simple_server import make_server

from backend.auth.accounts import initialize_admin
from backend.core.__main__ import LocalServer
from backend.core.app import create_app

from .data_dir import new_data_dir
from .serve import LocalRequestHandler


class Client:
    def __init__(self, port, tls=None):
        self.port = port
        self.tls = tls
        self.cookie = ""

    def raw(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        if self.cookie:
            headers["Cookie"] = self.cookie
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        if self.tls is None:
            connection = HTTPConnection("127.0.0.1", self.port, timeout=15)
        else:
            connection = HTTPSConnection("127.0.0.1", self.port, timeout=15, context=self.tls)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def api(self, method, path, status, body=None, headers=None):
        actual, response_headers, data = self.raw(method, "/api/v1" + path, body, headers)
        if actual != status:
            raise RuntimeError(f"{method} {path}: expected HTTP {status}, got {actual}")
        if "Set-Cookie" in response_headers:
            self.cookie = response_headers["Set-Cookie"].split(";", 1)[0]
        return json.loads(data) if data else None

    def login(self, login, password):
        return self.api("POST", "/auth/login", 200, {"login": login, "password": password})["user"]


def seed(port, admin_password):
    accounts = [("admin", admin_password)]
    admin = Client(port)
    admin.login(*accounts[0])

    def teacher(login, name):
        record = admin.api("POST", "/admin/teachers", 201, {
            "login": login, "display_name": name, "student_limit": 6,
            "storage_limit_bytes": 128 * 1024 * 1024,
        })
        temporary = record["temporary_password"]
        client = Client(port)
        client.login(login, temporary)
        changed = token_urlsafe(18)
        client.api("POST", "/auth/change-password", 200, {
            "current_password": temporary, "new_password": changed,
        })
        accounts.append((login, changed))
        return client, record["teacher"]["id"]

    owner, _ = teacher("demo.teacher.a", "演示教师甲")
    colleague, colleague_id = teacher("demo.teacher.b", "演示教师乙")
    outsider, _ = teacher("demo.teacher.c", "演示教师丙")

    def classroom(client, name):
        record = client.api("POST", "/classes", 201, {"name": name})
        return "/classes/" + record["classroom"]["id"]

    first = classroom(owner, "演示一班")
    second = classroom(outsider, "演示二班")
    invitation = owner.api("POST", first + "/invitations", 201, {
        "teacher_id": colleague_id,
    })["invitation"]
    colleague.api("POST", f"/classes/invitations/{invitation['id']}/accept", 200, {})

    def enroll(client, room, group_name, suffixes):
        group = client.api("POST", room + "/groups", 201, {"name": group_name})["group"]
        for suffix in suffixes:
            login = f"demo.student.{suffix}"
            record = client.api("POST", room + "/students", 201, {
                "login": login, "display_name": f"演示学生 {suffix}", "group_id": group["id"],
            })
            accounts.append((login, record["temporary_password"]))

    enroll(owner, first, "演示一组", ("a1", "a2"))
    enroll(owner, first, "演示二组", ("b1", "b2"))
    enroll(outsider, second, "演示外班组", ("c1",))
    return accounts


def initialize(data_dir):
    with new_data_dir(data_dir) as staging:
        app = create_app(staging, secure_cookie=False)
        password = token_urlsafe(18)
        initialize_admin(app.database, "admin", "演示管理员", password)
        with make_server("127.0.0.1", 0, app, server_class=LocalServer,
                         handler_class=LocalRequestHandler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                accounts = seed(server.server_port, password)
            finally:
                server.shutdown()
                thread.join()
    return accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        accounts = initialize(args.data_dir)
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print("Fictional demo credentials. Save privately; this output is shown once.")
    for login, password in accounts:
        print(f"{login}\t{password}")


if __name__ == "__main__":
    main()
