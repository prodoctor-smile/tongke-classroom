import re

from backend.core.http import ApiError, not_found
from backend.core.values import fields, invalid_field, resource_id
from backend.files import service as files

from . import groups, ingest, lifecycle as life

CHUNK_BYTES = 64 * 1024


def authorize_file(request, row):
    scope = request.db.execute("SELECT session_id,group_id FROM capture_segments WHERE file_id=?",
                               (row["id"],)).fetchone()
    if scope is None:
        return False
    if request.user["role"] == "student" and row["owner_id"] != request.user["id"]:
        return False
    try:
        life.group_access(request, scope["session_id"], scope["group_id"], archive=True)
    except ApiError as error:
        if error.status in (403, 404):
            return False
        raise
    return True


def enforce_file_scope(request, file_id):
    resource_id(file_id, "file_id")
    row = request.db.execute("SELECT * FROM stored_files WHERE id=?", (file_id,)).fetchone()
    # P2 invokes the authorizer for additional viewers, after its uploader shortcut.
    if (row and row["owner_id"] == request.user["id"] and row["purpose"] == "capture"
        and row["key"].startswith(ingest.FILE_KEY_PREFIX) and not authorize_file(request, row)):
        raise not_found()


def register_file_routes(router):
    def upload(request):
        if request.environ.get("HTTP_IDEMPOTENCY_KEY", "").startswith(ingest.FILE_KEY_PREFIX):
            raise invalid_field("Idempotency-Key")
        return files.upload(request)

    def get(request, file_id):
        enforce_file_scope(request, file_id)
        return files.get(request, file_id, authorize_file)

    def content(request, file_id):
        enforce_file_scope(request, file_id)
        return files.content(request, file_id, authorize_file)

    roles = ("teacher", "student")
    router.add("POST", "/files", upload, roles=roles, json_body=False)
    router.add("GET", "/files/{file_id}", get, roles=roles)
    router.add("GET", "/files/{file_id}/content", content, roles=roles)


def recording(request, session_id, group_id):
    fields(request.query, optional=("download",))
    download = request.query.get("download")
    if download not in (None, "1"):
        raise invalid_field("download")
    _, group = life.group_access(request, session_id, group_id, archive=True)
    if group["final_sequence"] is None or group["upload_status"] != "complete":
        raise life.conflict("本组尚无完整录制", "RECORDING_INCOMPLETE")
    segments = request.db.execute("""
        SELECT sequence,file_id,size_bytes,content_type
        FROM capture_segments WHERE session_id=? AND group_id=? ORDER BY sequence
    """, (session_id, group_id)).fetchall()
    if len(segments) != group["final_sequence"] + 1:
        raise life.conflict("本组录制仍有缺片", "RECORDING_INCOMPLETE")
    size = sum(item["size_bytes"] for item in segments)
    content_type = segments[0]["content_type"]
    disposition = "attachment" if download else "inline"
    ext = ingest.MEDIA[content_type]
    headers = [("Accept-Ranges", "bytes"), ("Content-Disposition", f'{disposition}; filename="recording.{ext}"')]
    requested = request.environ.get("HTTP_RANGE")
    if requested is None:
        start, end = 0, size - 1
        status = 200
    else:
        interval = parse_range(requested, size)
        if interval is None:
            return files.BinaryResponse([], content_type, status=416, headers=[
                ("Content-Range", f"bytes */{size}"), ("Content-Length", "0")])
        start, end = interval
        status = 206
        headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
    headers.append(("Content-Length", str(end - start + 1)))
    return files.BinaryResponse(chunks(request.database, segments, start, end),
                                content_type, headers=headers, status=status)


def parse_range(value, size):
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value)
    if match is None or not any(match.groups()):
        return None
    left, right = match.groups()
    if left:
        start, end = int(left), min(size - 1, int(right)) if right else size - 1
    else:
        start, end = max(0, size - int(right)), size - 1
    return (start, end) if start <= end else None


def chunks(database, segments, start, end):
    base = 0
    for segment in segments:
        size = segment["size_bytes"]
        if base > end:
            break
        if base + size > start:
            local_start = max(0, start - base)
            remaining = min(size, end - base + 1) - local_start
            with files.path_for(database, segment["file_id"]).open("rb") as stream:
                stream.seek(local_start)
                while remaining:
                    data = stream.read(min(remaining, CHUNK_BYTES))
                    if not data:
                        raise OSError("Stored media is shorter than its index")
                    remaining -= len(data)
                    yield data
        base += size


def register(router):
    router.add("PUT", groups.GROUP + "/status", groups.change_status, roles=("student",))
    router.add("PUT", groups.GROUP + "/segments/{sequence}", ingest.segment,
               roles=("student",), json_body=False)
    router.add("GET", groups.GROUP + "/segments", groups.list_segments, roles=("teacher", "student"))
    router.add("GET", groups.GROUP + "/recording", recording, roles=("teacher",))
