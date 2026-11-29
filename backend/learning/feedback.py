import json
from backend.classrooms.permissions import require_class_access
from backend.core.http import ApiError, Response, not_found
from backend.core.values import fields, new_id, utc_now, resource_id, option, paginate
from .common import encode, text, ids, listing, load, save

def sharing(request, class_id, body):
    scope = option(body["sharing"], "sharing", ("private", "selected_teachers"))
    if scope is None:
        raise ApiError(400, "VALIDATION_ERROR", "分享范围无效")
    recipients = ids(body["recipient_teacher_ids"], "recipient_teacher_ids")
    if scope == "private" and recipients or scope == "selected_teachers" and not recipients:
        raise ApiError(400, "VALIDATION_ERROR", "分享范围与接收教师不一致")
    for teacher_id in recipients:
        if not request.db.execute("SELECT 1 FROM class_teachers m JOIN accounts a ON a.id=m.teacher_id "
                                  "WHERE m.class_id=? AND a.id=? AND a.active=1", (class_id, teacher_id)).fetchone():
            raise not_found()
    return {"sharing": scope, "recipient_teacher_ids": recipients}

def visible(request, value):
    return value["student_id"] == request.user["id"] or (
        request.user["role"] == "teacher" and value["sharing"] == "selected_teachers" and
        request.user["id"] in value["recipient_teacher_ids"])

def create(request):
    fields(request.body, required=("class_id", "text", "sharing", "recipient_teacher_ids"))
    class_id = resource_id(request.body["class_id"], "class_id")
    require_class_access(request.db, request.user, class_id)
    now = utc_now()
    value = {"id": new_id(), "class_id": class_id, "student_id": request.user["id"],
             "text": text(request.body["text"], "text"), **sharing(request, class_id, request.body),
             "follow_ups": [], "created_at": now, "updated_at": now}
    request.db.execute("INSERT INTO learning_feedback VALUES (?,?,?,?,?)",
                       (value["id"], class_id, request.user["id"], now, encode(value)))
    return Response({"feedback": value}, 201)

def update(request, feedback_id):
    value = load(request.db, "learning_feedback", feedback_id)
    require_class_access(request.db, request.user, value["class_id"])
    if not visible(request, value):
        raise not_found()
    if request.user["role"] == "student":
        fields(request.body, required=("sharing", "recipient_teacher_ids"))
        value.update(sharing(request, value["class_id"], request.body))
    else:
        fields(request.body, required=("follow_up",))
        value["follow_ups"].append({"teacher_id": request.user["id"],
                                   "text": text(request.body["follow_up"], "follow_up"), "created_at": utc_now()})
    value["updated_at"] = utc_now()
    save(request.db, "learning_feedback", value)
    if request.user["role"] == "teacher":
        value["follow_ups"] = [f for f in value["follow_ups"] if f["teacher_id"] == request.user["id"]]
    return {"feedback": value}

def all_feedback(request):
    class_id = request.query.get("class_id")
    if class_id:
        require_class_access(request.db, request.user, class_id)
    values = []
    for row in request.db.execute("SELECT payload FROM learning_feedback ORDER BY created_at,id"):
        value = json.loads(row[0])
        if class_id and class_id != value["class_id"] or not visible(request, value):
            continue
        require_class_access(request.db, request.user, value["class_id"])
        if request.user["role"] == "teacher":
            # Only expose follow-ups belonging to the current receiving teacher.
            value["follow_ups"] = [f for f in value["follow_ups"] if f["teacher_id"] == request.user["id"]]
        values.append(value)
    return listing(request, values)

def recipients(request):
    fields(request.query, required=("class_id",), optional=("limit", "offset"))
    class_id = resource_id(request.query["class_id"], "class_id")
    require_class_access(request.db, request.user, class_id)
    return paginate(
        request,
        "SELECT a.id,a.display_name FROM class_teachers m JOIN accounts a ON a.id=m.teacher_id "
        "WHERE m.class_id=? AND a.active=1",
        (class_id,), order="a.created_at,a.id",
    )

def register(router):
    router.add("GET", "/feedback/recipients", recipients, roles=("student",))
    router.add("GET", "/feedback", all_feedback, roles=("teacher", "student"))
    router.add("POST", "/feedback", create, roles=("student",))
    router.add("PATCH", "/feedback/{feedback_id}", update, roles=("teacher", "student"))
