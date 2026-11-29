import hashlib
import json
import os
import re
import time
from http import HTTPStatus
from urllib.parse import unquote, quote

from backend.auth.routes import authenticate
from backend.classrooms.permissions import require_class_access
from backend.core.http import ApiError, Response, forbidden, not_found
from backend.core.values import new_id, utc_now, resource_id, option, invalid_field
from backend.learning.common import task_access

MAX_FILE_BYTES = 1024 * 1024 * 1024
LEASE_SECONDS = 3600

def metadata(row):
    return {key: row[key] for key in (
        "id", "class_id", "owner_id", "name", "content_type", "size_bytes",
        "purpose", "status", "created_at")}

def path_for(database, identifier, temporary=False):
    return database.data_dir / "files" / (identifier + (".part" if temporary else ".bin"))

def staging_path(database, identifier, attempt):
    return database.data_dir / "files" / (identifier + "." + attempt + ".part")

def remove_staging(path):
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        # A timed-out Windows worker can still hold its own staging file.
        # Its finally block removes that file after closing the stream.
        pass

def recover(database):
    with database.transaction(write=True) as db:
        rows = db.execute("SELECT * FROM stored_files WHERE status='uploading' AND lease_until < ?",
                          (int(time.time()),)).fetchall()
        for row in rows:
            fail(db, row)
            if row["attempt_id"]:
                remove_staging(staging_path(database, row["id"], row["attempt_id"]))
            path_for(database, row["id"], True).unlink(missing_ok=True)
            path_for(database, row["id"]).unlink(missing_ok=True)

def fail(db, row):
    db.execute("UPDATE teacher_quotas SET storage_reserved_bytes=storage_reserved_bytes-? WHERE teacher_id=?",
               (row["size_bytes"], row["quota_teacher_id"]))
    db.execute("UPDATE stored_files SET status='failed' WHERE id=?", (row["id"],))

def require_references(request, identifiers, class_id, purpose):
    for identifier in identifiers:
        row = request.db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
        if row is None or row["status"] != "ready" or row["class_id"] != class_id or (
            row["owner_id"] != request.user["id"] or row["purpose"] != purpose
        ):
            raise not_found()

def access(request, identifier, capture_authorizer=None):
    row = request.db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
    if row is None or row["status"] != "ready":
        raise not_found()
    require_class_access(request.db, request.user, row["class_id"])
    if row["owner_id"] == request.user["id"]:
        return row
    if row["purpose"] == "material":
        for item in request.db.execute("SELECT id,payload FROM learning_tasks WHERE class_id=?", (row["class_id"],)):
            task = json.loads(item["payload"])
            if identifier in task["material_file_ids"]:
                try:
                    task_access(request, task["id"])
                    return row
                except ApiError as error:
                    if error.status != 404:
                        raise
    if row["purpose"] == "submission":
        for item in request.db.execute(
            "SELECT s.task_id,s.student_id,v.payload FROM learning_submissions s "
            "JOIN submission_versions v ON v.submission_id=s.id"):
            version = json.loads(item["payload"])
            if identifier in version["file_ids"] and (
                item["student_id"] == request.user["id"] or request.user["role"] == "teacher"
            ):
                task = task_access(request, item["task_id"])
                if item["student_id"] == request.user["id"] or task["author_id"] == request.user["id"]:
                    return row
    if row["purpose"] == "capture" and capture_authorizer is not None:
        if capture_authorizer(request, row):
            return row
    raise not_found()

def upload(request):
    class_id = resource_id(request.query.get("class_id"), "class_id")
    classroom = require_class_access(request.db, request.user, class_id)
    purpose = option(request.query.get("purpose"), "purpose", ("material", "submission", "capture"))
    if purpose is None:
        raise invalid_field("purpose")
    if (purpose == "material" and request.user["role"] != "teacher") or (
        purpose == "submission" and request.user["role"] != "student"
    ):
        raise forbidden()
    length = request.environ.get("CONTENT_LENGTH", "")
    if not re.fullmatch(r"[0-9]{1,12}", length):
        raise invalid_field("Content-Length")
    size = int(length)
    if size > MAX_FILE_BYTES:
        raise ApiError(413, "BODY_TOO_LARGE", "文件超过上传上限")
    key = request.environ.get("HTTP_IDEMPOTENCY_KEY", "")
    if not 1 <= len(key) <= 128 or not key.isascii() or not key.isprintable():
        raise invalid_field("Idempotency-Key")
    try:
        name = unquote(request.environ.get("HTTP_X_FILE_NAME", ""), errors="strict")
    except UnicodeError as error:
        raise invalid_field("X-File-Name") from error
    if not 1 <= len(name) <= 255 or not name.isprintable() or "/" in name or "\\" in name:
        raise invalid_field("X-File-Name")
    content_type = request.environ.get("CONTENT_TYPE", "application/octet-stream").split(";")[0].lower()
    if not re.fullmatch(r"[a-z0-9!#$&^_.+-]+/[a-z0-9!#$&^_.+-]+", content_type):
        raise invalid_field("Content-Type")
    signature = json.dumps([class_id, purpose, name, content_type, size])
    previous = request.db.execute("SELECT * FROM stored_files WHERE owner_id=? AND key=?",
                                  (request.user["id"], key)).fetchone()
    if previous and previous["signature"] != signature:
        raise ApiError(409, "CONFLICT", "重试文件属性已变化")
    if previous and previous["status"] == "uploading" and previous["lease_until"] < time.time():
        fail(request.db, previous)
        if previous["attempt_id"]:
            remove_staging(staging_path(request.database, previous["id"], previous["attempt_id"]))
        path_for(request.database, previous["id"], True).unlink(missing_ok=True)
        path_for(request.database, previous["id"]).unlink(missing_ok=True)
        previous = request.db.execute("SELECT * FROM stored_files WHERE id=?", (previous["id"],)).fetchone()
    if previous and previous["status"] == "uploading":
        raise ApiError(503, "SERVICE_BUSY", "该文件正在上传，请稍后重试")
    replay = previous is not None and previous["status"] == "ready"
    identifier = previous["id"] if previous else new_id()
    attempt = new_id()
    if not replay:
        quota = request.db.execute("SELECT * FROM teacher_quotas WHERE teacher_id=?",
                                    (classroom["owner_id"],)).fetchone()
        if quota["storage_used_bytes"] + quota["storage_reserved_bytes"] + size > quota["storage_limit_bytes"]:
            raise ApiError(409, "QUOTA_EXCEEDED", "服务器存储额度不足", {"quota": "storage"})
        request.db.execute("UPDATE teacher_quotas SET storage_reserved_bytes=storage_reserved_bytes+? WHERE teacher_id=?",
                           (size, classroom["owner_id"]))
        if previous:
            request.db.execute("UPDATE stored_files SET status='uploading',lease_until=?,attempt_id=? WHERE id=?",
                               (int(time.time()) + LEASE_SECONDS, attempt, identifier))
        else:
            request.db.execute("INSERT INTO stored_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (identifier, class_id, request.user["id"], classroom["owner_id"],
                                name, content_type, size, purpose, "uploading", utc_now(),
                                int(time.time()) + LEASE_SECONDS, key, signature, None, attempt))
    # Finish the reservation before waiting on network I/O.
    request.db.commit()
    temporary = staging_path(request.database, identifier, attempt)
    digest = hashlib.sha256()
    try:
        temporary.parent.mkdir(parents=True, exist_ok=True)
        output = None if replay else temporary.open("wb")
        try:
            remaining = size
            while remaining:
                chunk = request.body_stream.read(min(65536, remaining))
                if not chunk:
                    raise ApiError(400, "VALIDATION_ERROR", "文件上传中断，请重试")
                digest.update(chunk)
                if output:
                    output.write(chunk)
                remaining -= len(chunk)
            if output:
                output.flush()
                os.fsync(output.fileno())
        finally:
            if output:
                output.close()
        request.db.execute("BEGIN IMMEDIATE")
        current_user = authenticate(request.db, request.session_token)
        if current_user is None or current_user["must_change_password"]:
            raise ApiError(401, "AUTH_REQUIRED", "会话已失效")
        require_class_access(request.db, current_user, class_id)
        row = request.db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
        if replay:
            if row["digest"] != digest.hexdigest():
                raise ApiError(409, "CONFLICT", "重试文件内容已变化")
        else:
            if row["status"] != "uploading" or row["attempt_id"] != attempt or row["lease_until"] < time.time():
                raise ApiError(409, "CONFLICT", "上传已过期，请重试")
            os.replace(temporary, path_for(request.database, identifier))
            request.db.execute("UPDATE stored_files SET status='ready',digest=? WHERE id=?",
                               (digest.hexdigest(), identifier))
            request.db.execute("UPDATE teacher_quotas SET storage_reserved_bytes=storage_reserved_bytes-?,"
                               "storage_used_bytes=storage_used_bytes+? WHERE teacher_id=?",
                               (size, size, classroom["owner_id"]))
        row = request.db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
        return Response({"file": metadata(row)}, 200 if replay else 201)
    except BaseException:
        request.db.rollback()
        if not replay:
            with request.database.transaction(write=True) as db:
                row = db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
                if row["status"] == "uploading" and row["attempt_id"] == attempt:
                    fail(db, row)
                    path_for(request.database, identifier).unlink(missing_ok=True)
            temporary.unlink(missing_ok=True)
        raise

class BinaryResponse(Response):
    def __init__(self, body, content_type, *, headers=(), status=200):
        super().__init__(None, status, list(headers))
        self.body = body
        self.content_type = content_type

    def send(self, start_response):
        headers = [*self.headers, ("Content-Type", self.content_type),
                   ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                   ("Content-Security-Policy", "sandbox; default-src 'none'")]
        start_response(f"{self.status} {HTTPStatus(self.status).phrase}", headers)
        return self.body

def get(request, file_id, capture_authorizer=None):
    return {"file": metadata(access(request, file_id, capture_authorizer))}

def content(request, file_id, capture_authorizer=None):
    row = access(request, file_id, capture_authorizer)
    size = row["size_bytes"]
    start, end, status = 0, size - 1, 200
    headers = [("Accept-Ranges", "bytes")]
    requested = request.environ.get("HTTP_RANGE")
    if requested:
        match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", requested)
        if len(requested) > 100 or match is None or not any(match.groups()) or not size:
            return BinaryResponse([], "application/octet-stream", status=416,
                                  headers=[("Content-Range", f"bytes */{size}"), ("Content-Length", "0")])
        left, right = match.groups()
        if left:
            start = int(left)
            end = min(int(right), size - 1) if right else size - 1
        else:
            start = max(0, size - int(right))
        if start > end:
            return BinaryResponse([], "application/octet-stream", status=416,
                                  headers=[("Content-Range", f"bytes */{size}"), ("Content-Length", "0")])
        status = 206
        headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
    count = max(0, end - start + 1)
    headers.append(("Content-Length", str(count)))
    disposition = "attachment" if request.query.get("download") == "1" else "inline"
    headers.append(("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(row['name'], safe='')}"))
    def chunks():
        with path_for(request.database, file_id).open("rb") as stream:
            stream.seek(start)
            remaining = count
            while remaining:
                chunk = stream.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    safe = row["content_type"]
    if safe not in ("application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp",
                    "audio/mpeg", "audio/wav", "audio/webm", "video/mp4", "video/webm", "text/plain"):
        safe = "application/octet-stream"
    return BinaryResponse(chunks(), safe, headers=headers, status=status)

def register(router, *, capture_authorizer=None):
    router.add("POST", "/files", upload, roles=("teacher", "student"), json_body=False)
    def get_metadata(request, file_id):
        return get(request, file_id, capture_authorizer)

    def get_content(request, file_id):
        return content(request, file_id, capture_authorizer)

    router.add("GET", "/files/{file_id}", get_metadata, roles=("teacher", "student"))
    router.add("GET", "/files/{file_id}/content", get_content, roles=("teacher", "student"))
