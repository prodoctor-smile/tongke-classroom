from backend.core.http import ApiError, Response, not_found
from backend.core.values import fields, label, new_id, option, paginate, resource_id, utc_now

from .permissions import require_class_owner


INVITATION_SELECT = """
    SELECT i.*, c.name AS class_name
    FROM class_invitations AS i JOIN classes AS c ON c.id = i.class_id
"""


def candidates(request, class_id):
    require_class_owner(request.db, request.user, class_id)
    select = """
        SELECT a.id, a.login, a.display_name FROM accounts AS a
        WHERE a.role = 'teacher' AND a.active = 1
          AND NOT EXISTS (
              SELECT 1 FROM class_teachers AS m WHERE m.class_id = ? AND m.teacher_id = a.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM class_invitations AS i WHERE i.class_id = ? AND i.teacher_id = a.id
          )
    """
    params = (class_id, class_id)
    q = request.query.get("q", "").strip()
    if q:
        q = label(q, "q")
        select += " AND (instr(lower(a.login), lower(?)) > 0 OR instr(lower(a.display_name), lower(?)) > 0)"
        params += (q, q)
    return paginate(request, select, params, order="a.created_at, a.id")


def invitation_page(request, predicate, value):
    select, params = INVITATION_SELECT + predicate, (value,)
    status = option(request.query.get("status"), "status", ("pending", "accepted"))
    if status is not None:
        select += " AND i.status = ?"
        params += (status,)
    return paginate(request, select, params, order="i.created_at, i.id")


def class_invitations(request, class_id):
    require_class_owner(request.db, request.user, class_id)
    return invitation_page(request, " WHERE i.class_id = ?", class_id)


def my_invitations(request):
    return invitation_page(request, " WHERE i.teacher_id = ?", request.user["id"])


def invitation_by_id(db, invitation_id, teacher_id):
    return db.execute(
        INVITATION_SELECT + " WHERE i.id = ? AND i.teacher_id = ?", (invitation_id, teacher_id),
    ).fetchone()


def invite(request, class_id):
    require_class_owner(request.db, request.user, class_id)
    fields(request.body, required=("teacher_id",))
    teacher_id = resource_id(request.body["teacher_id"], "teacher_id")
    if not request.db.execute(
        "SELECT 1 FROM accounts WHERE id = ? AND role = 'teacher' AND active = 1", (teacher_id,),
    ).fetchone():
        raise not_found()
    if request.db.execute(
        "SELECT 1 FROM class_teachers WHERE class_id = ? AND teacher_id = ?", (class_id, teacher_id),
    ).fetchone():
        raise ApiError(409, "ALREADY_MEMBER", "该教师已加入班级")
    existing = request.db.execute(
        INVITATION_SELECT + " WHERE i.class_id = ? AND i.teacher_id = ?", (class_id, teacher_id),
    ).fetchone()
    if existing:
        return {"invitation": dict(existing)}

    invitation_id = new_id()
    request.db.execute("""
        INSERT INTO class_invitations (id, class_id, teacher_id, invited_by, status, created_at)
        VALUES (?, ?, ?, ?, 'pending', ?)
    """, (invitation_id, class_id, teacher_id, request.user["id"], utc_now()))
    invitation = invitation_by_id(request.db, invitation_id, teacher_id)
    return Response({"invitation": dict(invitation)}, 201)


def accept(request, invitation_id):
    fields(request.body)
    teacher_id = request.user["id"]
    invitation = invitation_by_id(request.db, invitation_id, teacher_id)
    if invitation is None:
        raise not_found()
    if invitation["status"] == "accepted":
        return {"invitation": dict(invitation)}
    now = utc_now()
    request.db.execute("""
        INSERT INTO class_teachers (class_id, teacher_id, created_at) VALUES (?, ?, ?)
    """, (invitation["class_id"], teacher_id, now))
    request.db.execute("""
        UPDATE class_invitations SET status = 'accepted', accepted_at = ? WHERE id = ?
    """, (now, invitation_id))
    return {"invitation": dict(invitation_by_id(request.db, invitation_id, teacher_id))}


def register(router):
    teachers = ("teacher",)
    router.add("GET", "/classes/invitations", my_invitations, roles=teachers)
    router.add("POST", "/classes/invitations/{invitation_id}/accept", accept, roles=teachers)
    router.add("GET", "/classes/{class_id}/invite-candidates", candidates, roles=teachers)
    router.add("GET", "/classes/{class_id}/invitations", class_invitations, roles=teachers)
    router.add("POST", "/classes/{class_id}/invitations", invite, roles=teachers)
