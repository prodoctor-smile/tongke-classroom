from backend.auth.accounts import create_temporary_account, quota_exceeded, student_count
from backend.core.http import ApiError, Response
from backend.core.values import fields, label, new_id, paginate, resource_id, utc_now

from . import invitations
from .permissions import class_scope, require_class_access, require_class_owner, require_group


def list_classes(request):
    return paginate(request, class_scope(request.user), (request.user["id"],),
                    order="c.created_at, c.id")


def create_class(request):
    fields(request.body, required=("name",))
    name = label(request.body["name"], "name")
    class_id, teacher_id, now = new_id(), request.user["id"], utc_now()
    request.db.execute(
        "INSERT INTO classes (id, name, owner_id, created_at) VALUES (?, ?, ?, ?)",
        (class_id, name, teacher_id, now),
    )
    request.db.execute(
        "INSERT INTO class_teachers (class_id, teacher_id, created_at) VALUES (?, ?, ?)",
        (class_id, teacher_id, now),
    )
    return Response(get_class(request, class_id), 201)


def get_class(request, class_id):
    return {"classroom": dict(require_class_access(request.db, request.user, class_id))}


def list_groups(request, class_id):
    classroom = require_class_access(request.db, request.user, class_id)
    select, params = "SELECT * FROM class_groups WHERE class_id = ?", (class_id,)
    if classroom["membership"] == "student":
        select += " AND id = ?"
        params += (classroom["group_id"],)
    return paginate(request, select, params, order="created_at, id")


def create_group(request, class_id):
    require_class_owner(request.db, request.user, class_id)
    fields(request.body, required=("name",))
    name = label(request.body["name"], "name")
    if request.db.execute(
        "SELECT 1 FROM class_groups WHERE class_id = ? AND name = ?", (class_id, name),
    ).fetchone():
        raise ApiError(409, "DUPLICATE_GROUP", "同班已存在该小组名称")
    group = {"id": new_id(), "class_id": class_id, "name": name, "created_at": utc_now()}
    request.db.execute("""
        INSERT INTO class_groups (id, class_id, name, created_at)
        VALUES (:id, :class_id, :name, :created_at)
    """, group)
    return Response({"group": group}, 201)


def serialize_student(row):
    return dict(row) | {
        "active": bool(row["active"]),
        "must_change_password": bool(row["must_change_password"]),
    }


def list_students(request, class_id):
    require_class_access(request.db, request.user, class_id)
    select = """
        SELECT a.id, a.role, a.login, a.display_name, a.active, a.must_change_password,
               a.created_at, s.class_id, s.group_id, s.created_by
        FROM class_students AS s JOIN accounts AS a ON a.id = s.student_id
        WHERE s.class_id = ?
    """
    params = (class_id,)
    if "group_id" in request.query:
        group_id = resource_id(request.query["group_id"], "group_id")
        require_group(request.db, class_id, group_id)
        select += " AND s.group_id = ?"
        params += (group_id,)
    return paginate(request, select, params, order="created_at, id", serialize=serialize_student)


def create_student(request, class_id):
    require_class_owner(request.db, request.user, class_id)
    fields(request.body, required=("login", "display_name", "group_id"))
    group_id = resource_id(request.body["group_id"], "group_id")
    require_group(request.db, class_id, group_id)
    teacher_id = request.user["id"]
    limit = request.db.execute(
        "SELECT student_limit FROM teacher_quotas WHERE teacher_id = ?", (teacher_id,),
    ).fetchone()["student_limit"]
    count = student_count(request.db, teacher_id)
    if count >= limit:
        raise quota_exceeded("students", limit, count)

    student, secret = create_temporary_account(request.db, request.body, "student")
    request.db.execute("""
        INSERT INTO class_students (student_id, class_id, group_id, created_by) VALUES (?, ?, ?, ?)
    """, (student["id"], class_id, group_id, teacher_id))
    student.update(class_id=class_id, group_id=group_id, created_by=teacher_id)
    return Response({"student": student, "temporary_password": secret}, 201)


def list_teachers(request, class_id):
    require_class_access(request.db, request.user, class_id)
    select = """
        SELECT a.id, a.display_name, a.active, m.created_at,
               CASE WHEN c.owner_id = a.id THEN 'owner' ELSE 'collaborator' END AS membership
        FROM class_teachers AS m JOIN accounts AS a ON a.id = m.teacher_id
        JOIN classes AS c ON c.id = m.class_id WHERE m.class_id = ?
    """

    def serialize(row):
        return dict(row) | {"active": bool(row["active"])}

    return paginate(request, select, (class_id,), order="m.created_at, a.id", serialize=serialize)


def register(router):
    teachers, members = ("teacher",), ("teacher", "student")
    router.add("GET", "/classes", list_classes, roles=members)
    router.add("POST", "/classes", create_class, roles=teachers)
    invitations.register(router)
    router.add("GET", "/classes/{class_id}", get_class, roles=members)
    router.add("GET", "/classes/{class_id}/groups", list_groups, roles=members)
    router.add("POST", "/classes/{class_id}/groups", create_group, roles=teachers)
    router.add("GET", "/classes/{class_id}/students", list_students, roles=teachers)
    router.add("POST", "/classes/{class_id}/students", create_student, roles=teachers)
    router.add("GET", "/classes/{class_id}/teachers", list_teachers, roles=teachers)
