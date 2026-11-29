import re

from backend.core.http import ApiError, Response
from backend.core.values import invalid_field, page_number
from backend.files import service as files

from . import groups, lifecycle as life

MAX_SEGMENT_BYTES = 16 * 1024 * 1024
FILE_KEY_PREFIX = "t04/"
MEDIA = {
    "audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg",
    "audio/wav": "wav", "audio/mpeg": "mp3",
    "video/webm": "webm", "video/mp4": "mp4",
}


def segment(request, session_id, group_id, sequence):
    index = page_number(sequence, "sequence", 0, groups.MAX_SEQUENCE)
    row, group = life.group_access(request, session_id, group_id)
    now = life.utc_now()
    row = life.advance_session(request.db, row, now)
    recorder_id = groups.recorder(request, request.environ.get("HTTP_X_RECORDER_ID"))
    scope = (session_id, group_id, index)
    previous = request.db.execute("""
        SELECT * FROM capture_segments WHERE session_id=? AND group_id=? AND sequence=?
    """, scope).fetchone()
    verify_writer(request, group, recorder_id)
    start, end, content_type = read_headers(request, row["mode"])
    verify_interval(request.db, row, group, scope, previous, start, end, content_type, now)

    request.query = {"class_id": row["class_id"], "purpose": "capture"}
    request.environ.update(
        HTTP_IDEMPOTENCY_KEY=f"{FILE_KEY_PREFIX}{session_id}/{group_id}/{index}",
        HTTP_X_FILE_NAME=f"segment-{index}-{start}-{end}.{MEDIA[content_type]}",
        CONTENT_TYPE=content_type,
    )
    uploaded = files.upload(request)
    stored = uploaded.data["file"]
    try:
        row, group = life.group_access(request, session_id, group_id)
        now = life.utc_now()
        row = life.advance_session(request.db, row, now)
        verify_writer(request, group, recorder_id)
        verify_interval(request.db, row, group, scope, previous, start, end, content_type, now)
        if previous is None:
            request.db.execute("""
                INSERT INTO capture_segments
                (session_id,group_id,sequence,start_ms,end_ms,file_id,size_bytes,content_type,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (*scope, start, end, stored["id"], stored["size_bytes"], content_type, now))
            count = life.segment_counts(request.db, session_id, group_id)["received_count"]
            upload = groups.actual_upload_status("uploading", group["final_sequence"], count)
            request.db.execute("""
                UPDATE capture_groups SET upload_status=?,updated_at=?
                WHERE session_id=? AND group_id=?
            """, (upload, now, session_id, group_id))
        saved = request.db.execute("""
            SELECT * FROM capture_segments WHERE session_id=? AND group_id=? AND sequence=?
        """, scope).fetchone()
        return Response({"segment": dict(saved), "server_now": now}, 200 if previous else 201)
    except BaseException:
        if uploaded.status == 201:
            discard_uncommitted_file(request, stored["id"])
        raise


def verify_writer(request, group, recorder_id):
    if group["recording_started_at"] is None:
        raise life.conflict("设备尚未取得采集许可", "DEVICE_NOT_READY")
    if not groups.writer_matches(request, group, recorder_id):
        raise life.conflict("当前设备没有本组采集许可", "RECORDER_CONFLICT")


def read_headers(request, mode):
    env = request.environ
    length = env.get("CONTENT_LENGTH", "")
    if not re.fullmatch(r"[0-9]{1,12}", length) or int(length) == 0:
        raise invalid_field("Content-Length")
    if int(length) > MAX_SEGMENT_BYTES:
        raise ApiError(413, "BODY_TOO_LARGE", "分片超过 16 MiB")
    start = page_number(env.get("HTTP_X_START_MS", ""), "X-Start-Ms", 0, life.MAX_WINDOW_MS)
    end = page_number(env.get("HTTP_X_END_MS", ""), "X-End-Ms", 1, life.MAX_WINDOW_MS)
    if end <= start:
        raise invalid_field("X-End-Ms")
    content_type = env.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if mode == "preview" or content_type not in MEDIA or (
        mode == "audio" and not content_type.startswith("audio/")
    ) or (mode == "audiovisual" and not content_type.startswith("video/")):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "媒体类型与本节采集模式不符")
    return start, end, content_type


def verify_interval(db, row, group, scope, previous, start, end, content_type, now):
    if previous is not None:
        if (start, end, content_type) != (previous["start_ms"], previous["end_ms"], previous["content_type"]):
            raise life.conflict("重试分片的时间或格式已变化", "SEGMENT_CONFLICT")
        return
    if row["status"] not in ("running", "ended") or now > life.supplement_until(row):
        raise life.conflict("本节分片补传窗口已结束", "SUPPLEMENT_CLOSED")
    first_ms = life.elapsed_ms(row["started_at"], group["recording_started_at"])
    last_ms = life.elapsed_ms(row["started_at"], min(now, row["ended_at"] or row["scheduled_end_at"]))
    if start < first_ms or end > last_ms:
        raise life.conflict("分片时间超出本组采集窗口", "OUTSIDE_CAPTURE_WINDOW")
    index = scope[2]
    if group["final_sequence"] is not None and index > group["final_sequence"]:
        raise life.conflict("分片超过已声明的最后序号", "FINAL_SEQUENCE_CONFLICT")
    neighbors = db.execute("""
        SELECT * FROM capture_segments WHERE session_id=? AND group_id=?
        AND sequence IN (
            SELECT max(sequence) FROM capture_segments WHERE session_id=?1 AND group_id=?2 AND sequence<?3
            UNION ALL
            SELECT min(sequence) FROM capture_segments WHERE session_id=?1 AND group_id=?2 AND sequence>?3
        )
    """, scope).fetchall()
    for neighbor in neighbors:
        if neighbor["content_type"] != content_type:
            raise life.conflict("同一设备的分片格式须保持一致", "SEGMENT_FORMAT_CONFLICT")
        if (neighbor["sequence"] < index and neighbor["end_ms"] > start) or (
            neighbor["sequence"] > index and neighbor["start_ms"] < end
        ):
            raise life.conflict("分片序号和时间区间相冲突", "SEGMENT_ORDER_CONFLICT")


def discard_uncommitted_file(request, identifier):
    # P2 has committed its reservation, but readiness and our binding are still in this transaction.
    attempt = request.db.execute("SELECT attempt_id FROM stored_files WHERE id=?", (identifier,)).fetchone()[0]
    request.db.rollback()
    with request.database.transaction(write=True) as db:
        row = db.execute("SELECT * FROM stored_files WHERE id=?", (identifier,)).fetchone()
        if row["status"] == "uploading" and row["attempt_id"] == attempt:
            files.path_for(request.database, identifier).unlink(missing_ok=True)
            files.fail(db, row)
