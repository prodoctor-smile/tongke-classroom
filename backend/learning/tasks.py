import json
from backend.classrooms.permissions import require_class_access, require_group
from backend.core.http import ApiError, Response, not_found
from backend.core.values import fields, new_id, utc_now, label, resource_id, option, paginate
from .common import encode, text, ids, timestamp, score, listing, save, task_access, target_student

TASK_FIELDS = ("class_id", "title", "description", "due_at", "group_ids", "material_file_ids", "rubric")

def validate(request, body, task_id):
    from backend.files.service import require_references
    fields(body, required=TASK_FIELDS)
    class_id = resource_id(body["class_id"], "class_id")
    require_class_access(request.db, request.user, class_id)
    groups = ids(body["group_ids"], "group_ids")
    for group in groups:
        require_group(request.db, class_id, group)
    materials = ids(body["material_file_ids"], "material_file_ids")
    require_references(request, materials, class_id, "material")
    rubric = body["rubric"]
    if not isinstance(rubric, dict):
        raise ApiError(400, "VALIDATION_ERROR", "评分标准无效")
    fields(rubric, required=("dimensions",))
    dimensions = rubric["dimensions"]
    if not isinstance(dimensions, list) or not 1 <= len(dimensions) <= 30:
        raise ApiError(400, "VALIDATION_ERROR", "评分维度须为 1–30 项")
    output = []
    for item in dimensions:
        if not isinstance(item, dict):
            raise ApiError(400, "VALIDATION_ERROR", "评分维度无效")
        fields(item, required=("name", "max_score"), optional=("id",))
        output.append({"id": resource_id(item["id"], "id") if "id" in item else new_id(),
                       "name": label(item["name"], "name"),
                       "max_score": score(item["max_score"], "max_score", 10000)})
    if len({item["id"] for item in output}) != len(output):
        raise ApiError(400, "VALIDATION_ERROR", "评分维度 ID 重复")
    return {"class_id": class_id, "title": label(body["title"], "title"),
            "description": text(body["description"], "description"),
            "due_at": timestamp(body["due_at"], "due_at", nullable=True),
            "group_ids": groups, "material_file_ids": materials, "rubric": {"dimensions": output}}

def rubric_version(request, task):
    identifier = new_id()
    request.db.execute("INSERT INTO rubric_versions VALUES (?,?,?,?)",
                       (identifier, task["id"], encode(task["rubric"]), utc_now()))
    task["rubric_version_id"] = identifier

def create(request):
    task = validate(request, request.body, None)
    task.update(id=new_id(), author_id=request.user["id"], status="draft",
                created_at=utc_now(), published_at=None, rubric_version_id=None)
    request.db.execute("INSERT INTO learning_tasks VALUES (?,?,?,?,?)",
                       (task["id"], task["class_id"], task["author_id"], task["created_at"], encode(task)))
    rubric_version(request, task)
    save(request.db, "learning_tasks", task)
    return Response({"task": task}, 201)

def update(request, task_id):
    task = task_access(request, task_id, author=True)
    if task["status"] != "draft":
        raise ApiError(409, "CONFLICT", "已发布任务不可修改")
    fields(request.body, optional=TASK_FIELDS[1:])
    merged = {key: task[key] for key in TASK_FIELDS}
    merged.update(request.body)
    task.update(validate(request, merged, task_id))
    if "rubric" in request.body:
        rubric_version(request, task)
    save(request.db, "learning_tasks", task)
    return {"task": task}

def publish(request, task_id):
    fields(request.body)
    task = task_access(request, task_id, author=True)
    if task["status"] == "draft":
        task.update(status="published", published_at=utc_now())
        save(request.db, "learning_tasks", task)
    return {"task": task}

def get(request, task_id):
    return {"task": task_access(request, task_id)}

def all_tasks(request):
    class_id = resource_id(request.query.get("class_id"), "class_id")
    classroom = require_class_access(request.db, request.user, class_id)
    status = option(request.query.get("status"), "status", ("draft", "published"))
    values = [json.loads(row[0]) for row in request.db.execute(
        "SELECT payload FROM learning_tasks WHERE class_id=? ORDER BY created_at,id", (class_id,))]
    if request.user["role"] == "student":
        values = [t for t in values if t["status"] == "published" and
                  (not t["group_ids"] or classroom["group_id"] in t["group_ids"])]
    if status:
        values = [t for t in values if t["status"] == status]
    return listing(request, values)

def guidance(request, task_id):
    task = task_access(request, task_id)
    if request.environ["REQUEST_METHOD"] == "POST":
        task_access(request, task_id, author=True)
        fields(request.body, required=("text",), optional=("group_id", "student_id"))
        group = request.body.get("group_id")
        student = request.body.get("student_id")
        if bool(group) == bool(student):
            raise ApiError(400, "VALIDATION_ERROR", "请选择一个指导目标")
        if group:
            resource_id(group, "group_id")
            require_group(request.db, task["class_id"], group)
            if task["group_ids"] and group not in task["group_ids"]:
                raise not_found()
        else:
            target_student(request.db, task, student)
        value = {"id": new_id(), "task_id": task_id, "teacher_id": request.user["id"],
                 "group_id": group, "student_id": student,
                 "text": text(request.body["text"], "text"), "created_at": utc_now()}
        request.db.execute("INSERT INTO learning_guidance VALUES (?,?,?,?)",
                           (value["id"], task_id, value["created_at"], encode(value)))
        return Response({"guidance": value}, 201)
    if request.user["role"] == "teacher":
        task_access(request, task_id, author=True)
    values = [json.loads(r[0]) for r in request.db.execute(
        "SELECT payload FROM learning_guidance WHERE task_id=? ORDER BY created_at,id", (task_id,))]
    if request.user["role"] == "student":
        membership = target_student(request.db, task, request.user["id"])
        values = [v for v in values if v["student_id"] == request.user["id"] or
                  v["group_id"] == membership["group_id"]]
    return listing(request, values)

def collaborators(request, task_id):
    fields(request.query, optional=("limit", "offset"))
    task = task_access(request, task_id)
    member = target_student(request.db, task, request.user["id"])
    return paginate(
        request,
        "SELECT a.id,a.display_name FROM class_students s JOIN accounts a ON a.id=s.student_id "
        "WHERE s.class_id=? AND s.group_id=? AND a.active=1 AND a.id!=?",
        (task["class_id"], member["group_id"], request.user["id"]),
        order="a.created_at,a.id",
    )

def register(router):
    router.add("GET", "/tasks", all_tasks, roles=("teacher", "student"))
    router.add("POST", "/tasks", create, roles=("teacher",))
    router.add("GET", "/tasks/{task_id}", get, roles=("teacher", "student"))
    router.add("PATCH", "/tasks/{task_id}", update, roles=("teacher",))
    router.add("POST", "/tasks/{task_id}/publish", publish, roles=("teacher",))
    router.add("GET", "/tasks/{task_id}/collaborators", collaborators, roles=("student",))
    router.add("GET", "/tasks/{task_id}/guidance", guidance, roles=("teacher", "student"))
    router.add("POST", "/tasks/{task_id}/guidance", guidance, roles=("teacher",))
