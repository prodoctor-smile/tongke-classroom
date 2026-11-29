import re

from backend.core.values import fields, invalid_field, number, option, paginate, resource_id

from . import lifecycle as life

DEVICES = ("pending", "ready", "recording", "stopped", "denied", "failed")
UPLOADS = ("idle", "uploading", "offline", "failed", "complete")
MAX_SEQUENCE = 1_000_000
GROUP = "/sessions/{session_id}/groups/{group_id}"


def writer_matches(request, group, recorder_id):
    return group["writer_id"] == request.user["id"] and group["recorder_id"] == recorder_id


def recorder(request, value):
    return request.user["id"] if value is None else resource_id(value, "recorder_id")


def change_status(request, session_id, group_id):
    body = request.body
    fields(body, required=("device_status", "upload_status"), optional=("error_code", "recorder_id", "final_sequence"))
    device = option(body["device_status"], "device_status", DEVICES)
    upload = option(body["upload_status"], "upload_status", UPLOADS)
    if device is None:
        raise invalid_field("device_status")
    if upload is None:
        raise invalid_field("upload_status")
    error = body.get("error_code")
    if error is not None and (not isinstance(error, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", error)):
        raise invalid_field("error_code")
    recorder_id = recorder(request, body.get("recorder_id"))
    row, group = life.group_access(request, session_id, group_id)
    now = life.utc_now()
    row = life.advance_session(request.db, row, now)
    status = row["status"]
    if status in ("cancelled", "failed") or (status == "ended" and not row["started_at"]):
        raise life.conflict("会话未采集", "SESSION_CLOSED")
    capture_start = group["recording_started_at"]
    same_writer = writer_matches(request, group, recorder_id)
    if capture_start and not same_writer:
        raise life.conflict("本组已有采集设备", "RECORDER_CONFLICT")
    if capture_start and device in ("pending", "ready"):
        raise life.conflict("本组已获采集许可", "RECORDER_ALREADY_STARTED")
    writer, recording_id = group["writer_id"], group["recorder_id"]
    if device == "recording":
        if row["mode"] == "preview":
            raise life.conflict("本服务尚未提供媒体预览", "PREVIEW_UNAVAILABLE")
        if status != "running":
            raise life.conflict("会话当前不可采集", "SESSION_NOT_RUNNING")
        if not life.member(request.db, session_id, group_id, request.user["id"]):
            raise life.conflict("该学生不在本节组内名单", "NOT_CAPTURE_MEMBER")
        if not same_writer or group["device_status"] not in ("ready", "recording"):
            raise life.conflict("请先确认本机设备就绪", "DEVICE_NOT_READY")
        capture_start = capture_start or now
    elif device == "ready":
        if status == "ended":
            raise life.conflict("会话已结束", "SESSION_CLOSED")
        writer, recording_id = request.user["id"], recorder_id
    elif not capture_start:
        writer, recording_id = None, None

    counts = life.segment_counts(request.db, session_id, group_id)
    final = group["final_sequence"]
    declared = body.get("final_sequence")
    if declared is None and upload == "complete" and final is None:
        declared = counts["highest_sequence"]
        if declared is None:
            raise life.conflict("本组尚无已接收分片", "NO_SEGMENTS")
    if declared is not None:
        declared = number(declared, "final_sequence", MAX_SEQUENCE)
        if not capture_start or device not in ("stopped", "failed", "denied"):
            raise life.conflict("请在设备停止后声明最后一片", "RECORDER_NOT_STOPPED")
        if final is not None and declared != final:
            raise life.conflict("最后一片的序号已保存", "FINAL_SEQUENCE_CONFLICT")
        if counts["highest_sequence"] is not None and declared < counts["highest_sequence"]:
            raise life.conflict("最后一片序号小于已接收分片", "FINAL_SEQUENCE_CONFLICT")
        final = declared
    if upload in ("uploading", "complete") and not capture_start:
        raise life.conflict("设备尚未取得采集许可", "DEVICE_NOT_READY")

    upload = actual_upload_status(upload, final, counts["received_count"])
    request.db.execute("""
        UPDATE capture_groups SET device_status=?,upload_status=?,error_code=?,updated_at=?,writer_id=?,
            recorder_id=?,recording_started_at=?,final_sequence=? WHERE session_id=? AND group_id=?
    """, (device, upload, error, now, writer, recording_id, capture_start, final, session_id, group_id))
    group = life.require_group(request.db, session_id, group_id)
    return {"group_status": life.group_view(request.db, row, group, now), "server_now": now}


def actual_upload_status(status, final, count):
    if final is not None and count == final + 1:
        return "complete"
    return "uploading" if final is not None and status in ("idle", "complete") else status


def list_segments(request, session_id, group_id):
    fields(request.query, optional=("limit", "offset"))
    row, group = life.group_access(request, session_id, group_id, archive=True)
    now = life.read_now(request)
    result = paginate(request, "SELECT * FROM capture_segments WHERE session_id=? AND group_id=?",
                      (session_id, group_id), order="sequence")
    result.update(group_status=life.group_view(request.db, row, group, now), server_now=now)
    return result
