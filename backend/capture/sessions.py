from backend.classrooms.permissions import require_class_access
from backend.core.http import Response, not_found
from backend.core.values import fields, flag, invalid_field, new_id, option, paginate, resource_id
from backend.learning.common import ids, task_access

from . import lifecycle as life


def list_sessions(request):
    fields(request.query, required=("class_id",), optional=("status", "limit", "offset"))
    class_id = resource_id(request.query["class_id"], "class_id")
    classroom = require_class_access(request.db, request.user, class_id)
    status = option(request.query.get("status"), "status", life.STATES)
    group_id = classroom["group_id"]
    now = life.read_now(request)
    return paginate(request, """
        SELECT s.* FROM capture_sessions AS s WHERE s.class_id=?
        AND (? IS NULL OR s.status=?)
        AND (? IS NULL OR EXISTS (
            SELECT 1 FROM capture_groups AS g WHERE g.session_id=s.id AND g.group_id=?
        ))
    """, (class_id, status, status, group_id, group_id), order="created_at,id",
        serialize=lambda row: life.session_view(request, row, classroom, now))


def create(request):
    body = request.body
    fields(body, required=("class_id", "scheduled_start_at", "scheduled_end_at", "time_zone",
                          "mode", "group_ids", "auto_start"), optional=("task_id",))
    class_id = resource_id(body["class_id"], "class_id")
    classroom = require_class_access(request.db, request.user, class_id)
    now = life.utc_now()
    scheduled_start = life.time_point(body["scheduled_start_at"], "scheduled_start_at")
    scheduled_end = life.time_point(body["scheduled_end_at"], "scheduled_end_at")
    if scheduled_end <= max(scheduled_start, now) or scheduled_end[:10] > "9999-12-30" or (
        life.elapsed_ms(scheduled_start, scheduled_end) > life.MAX_WINDOW_MS
    ):
        raise invalid_field("scheduled_end_at")
    mode = option(body["mode"], "mode", life.MODES)
    if mode is None:
        raise invalid_field("mode")
    time_zone = life.zone_name(body["time_zone"])
    auto_start = flag(body["auto_start"], "auto_start")
    groups = ids(body["group_ids"], "group_ids")
    allowed = {row["id"] for row in request.db.execute("SELECT id FROM class_groups WHERE class_id=?", (class_id,))}
    task_id = body.get("task_id")
    if task_id is not None:
        task = task_access(request, resource_id(task_id, "task_id"), author=True)
        if task["class_id"] != class_id:
            raise not_found()
        if task["status"] != "published":
            raise life.conflict("只能关联已发布的任务", "TASK_NOT_PUBLISHED")
        if task["group_ids"]:
            allowed.intersection_update(task["group_ids"])
    if set(groups) - allowed:
        raise not_found()
    groups = groups or sorted(allowed)
    if not groups:
        raise invalid_field("group_ids")
    session_id = new_id()
    request.db.execute("""
        INSERT INTO capture_sessions
        (id,class_id,task_id,created_by,scheduled_start_at,scheduled_end_at,time_zone,mode,auto_start,status,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,'scheduled',?)
    """, (session_id, class_id, task_id, request.user["id"], scheduled_start, scheduled_end,
          time_zone, mode, auto_start, now))
    request.db.executemany("INSERT INTO capture_groups (session_id,group_id) VALUES (?,?)",
                           ((session_id, identifier) for identifier in groups))
    row = life.advance_session(request.db, life.lookup(request.db, session_id), now)
    return Response({"session": life.session_view(request, row, classroom, now), "server_now": now}, 201)


def get(request, session_id):
    row, classroom = life.access(request, session_id)
    now = life.read_now(request)
    return {"session": life.session_view(request, row, classroom, now), "server_now": now}


def action(request, session_id, action):
    fields(request.body)
    row, classroom = life.access(request, session_id, owner=True)
    now = life.utc_now()
    row = life.advance_session(request.db, row, now)
    status = row["status"]
    if action == "start":
        if status == "scheduled":
            if life.elapsed_ms(now, row["scheduled_end_at"]) > life.MAX_WINDOW_MS:
                raise life.conflict("距离截止超过最长采集时长", "START_TOO_EARLY")
            life.start(request.db, row, now)
        elif status != "running":
            raise life.conflict("会话已停止，无法开始", "SESSION_NOT_SCHEDULED")
    elif action == "end":
        if status == "running":
            request.db.execute("UPDATE capture_sessions SET status='ended',ended_at=? WHERE id=?",
                               (now, session_id))
        elif status != "ended":
            raise life.conflict("会话未开始", "SESSION_NOT_RUNNING")
    elif action == "cancel":
        if status == "scheduled":
            request.db.execute("UPDATE capture_sessions SET status='cancelled',ended_at=? WHERE id=?",
                               (now, session_id))
        elif status != "cancelled":
            raise life.conflict("只有预约中的会话可以取消", "SESSION_NOT_SCHEDULED")
    else:
        raise not_found()
    updated = life.lookup(request.db, session_id)
    return {"session": life.session_view(request, updated, classroom, now), "server_now": now}


def register(router):
    both = ("teacher", "student")
    router.add("GET", "/sessions", list_sessions, roles=both)
    router.add("POST", "/sessions", create, roles=("teacher",))
    router.add("GET", "/sessions/{session_id}", get, roles=both)
    router.add("POST", "/sessions/{session_id}/{action}", action, roles=("teacher",))
