from backend.core.http import forbidden, not_found


def class_scope(user):
    role = user["role"]
    if role == "teacher":
        return """
            SELECT c.*, CASE WHEN c.owner_id = m.teacher_id THEN 'owner'
                             ELSE 'collaborator' END AS membership, NULL AS group_id
            FROM classes AS c JOIN class_teachers AS m ON m.class_id = c.id
            WHERE m.teacher_id = ?
        """
    if role == "student":
        return """
            SELECT c.*, 'student' AS membership, s.group_id
            FROM classes AS c JOIN class_students AS s ON s.class_id = c.id
            WHERE s.student_id = ?
        """
    raise forbidden()


def require_class_access(db, user, class_id):
    row = db.execute(class_scope(user) + " AND c.id = ?", (user["id"], class_id)).fetchone()
    if row is None:
        raise not_found()
    return row


def require_class_owner(db, user, class_id):
    classroom = require_class_access(db, user, class_id)
    if classroom["membership"] != "owner":
        raise forbidden()
    return classroom


def require_group(db, class_id, group_id):
    row = db.execute(
        "SELECT * FROM class_groups WHERE id = ? AND class_id = ?", (group_id, class_id),
    ).fetchone()
    if row is None:
        raise not_found()
    return row
