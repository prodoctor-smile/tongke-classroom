from backend.core.http import Response, not_found
from backend.core.values import (
    MAX_ACCOUNT_QUOTA, MAX_STORAGE_BYTES, MAX_TEACHER_LIMIT, fields, flag, invalid_field, number, option, paginate,
)

from .accounts import create_temporary_account, quota_below_usage, quota_exceeded, serialize_user


TEACHER_SELECT = """
    SELECT a.*, q.student_limit, q.storage_limit_bytes, q.storage_used_bytes,
           q.storage_reserved_bytes,
           (SELECT COUNT(*) FROM class_students AS s WHERE s.created_by = a.id) AS student_count
    FROM accounts AS a JOIN teacher_quotas AS q ON q.teacher_id = a.id
    WHERE a.role = 'teacher'
"""
QUOTA_FIELDS = ("student_limit", "storage_limit_bytes")


def serialize_teacher(row):
    return serialize_user(row) | {
        key: row[key] for key in (*QUOTA_FIELDS, "student_count",
                                  "storage_used_bytes", "storage_reserved_bytes")
    }


def teacher_by_id(db, teacher_id):
    row = db.execute(TEACHER_SELECT + " AND a.id = ?", (teacher_id,)).fetchone()
    if row is None:
        raise not_found()
    return row


def teacher_limit(request):
    row = request.db.execute("""
        SELECT teacher_limit,
               (SELECT COUNT(*) FROM accounts WHERE role = 'teacher') AS teacher_count
        FROM platform_settings WHERE id = 1
    """).fetchone()
    return dict(row)


def update_teacher_limit(request):
    fields(request.body, required=("teacher_limit",))
    limit = number(request.body["teacher_limit"], "teacher_limit", MAX_TEACHER_LIMIT)
    count = teacher_limit(request)["teacher_count"]
    if limit < count:
        raise quota_below_usage("teachers", limit, count)
    request.db.execute("UPDATE platform_settings SET teacher_limit = ? WHERE id = 1", (limit,))
    return {"teacher_limit": limit, "teacher_count": count}


def list_teachers(request):
    active = option(request.query.get("active"), "active", ("true", "false"))
    select, params = TEACHER_SELECT, ()
    if active is not None:
        select += " AND a.active = ?"
        params = (active == "true",)
    return paginate(request, select, params, order="created_at, id", serialize=serialize_teacher)


def create_teacher(request):
    fields(request.body, required=("login", "display_name", *QUOTA_FIELDS))
    settings = teacher_limit(request)
    if settings["teacher_count"] >= settings["teacher_limit"]:
        raise quota_exceeded("teachers", settings["teacher_limit"], settings["teacher_count"])

    student_limit = number(request.body["student_limit"], "student_limit", MAX_ACCOUNT_QUOTA)
    storage_limit = number(request.body["storage_limit_bytes"], "storage_limit_bytes", MAX_STORAGE_BYTES)
    user, secret = create_temporary_account(request.db, request.body, "teacher")
    request.db.execute("""
        INSERT INTO teacher_quotas (teacher_id, student_limit, storage_limit_bytes)
        VALUES (?, ?, ?)
    """, (user["id"], student_limit, storage_limit))
    teacher = serialize_teacher(teacher_by_id(request.db, user["id"]))
    return Response({"teacher": teacher, "temporary_password": secret}, 201)


def update_teacher(request, teacher_id):
    fields(request.body, optional=("active", *QUOTA_FIELDS))
    if not request.body:
        raise invalid_field("body")
    teacher = teacher_by_id(request.db, teacher_id)
    student_limit = number(request.body.get("student_limit", teacher["student_limit"]),
                           "student_limit", MAX_ACCOUNT_QUOTA)
    storage_limit = number(request.body.get("storage_limit_bytes", teacher["storage_limit_bytes"]),
                           "storage_limit_bytes", MAX_STORAGE_BYTES)
    used = teacher["storage_used_bytes"] + teacher["storage_reserved_bytes"]
    if student_limit < teacher["student_count"]:
        raise quota_below_usage("students", student_limit, teacher["student_count"])
    if storage_limit < used:
        raise quota_below_usage("storage_bytes", storage_limit, used)

    if "active" in request.body:
        active = flag(request.body["active"], "active")
        request.db.execute("UPDATE accounts SET active = ? WHERE id = ?", (active, teacher_id))
        if not active:
            request.db.execute("DELETE FROM sessions WHERE account_id = ?", (teacher_id,))
    request.db.execute("""
        UPDATE teacher_quotas SET student_limit = ?, storage_limit_bytes = ? WHERE teacher_id = ?
    """, (student_limit, storage_limit, teacher_id))
    return {"teacher": serialize_teacher(teacher_by_id(request.db, teacher_id))}


def register(router):
    administrators = ("admin",)
    router.add("GET", "/admin/teacher-limit", teacher_limit, roles=administrators)
    router.add("PATCH", "/admin/teacher-limit", update_teacher_limit, roles=administrators)
    router.add("GET", "/admin/teachers", list_teachers, roles=administrators)
    router.add("POST", "/admin/teachers", create_teacher, roles=administrators)
    router.add("PATCH", "/admin/teachers/{teacher_id}", update_teacher, roles=administrators)
