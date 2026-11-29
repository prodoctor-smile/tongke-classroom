import json
from backend.classrooms.permissions import require_group
from backend.core.http import ApiError, Response, not_found
from backend.core.values import fields, new_id, utc_now, label, option, flag
from .common import (encode, text, ids, timestamp, listing, load, save,
                     task_access, target_student, replay)
STAGES = ("design", "implementation", "iteration", "presentation")

def access(request, submission_id, author=False):
    submission = load(request.db, "learning_submissions", submission_id)
    task = task_access(request, submission["task_id"], author=author)
    if request.user["id"] not in (submission["student_id"], task["author_id"]):
        raise not_found()
    return submission, task

def validate(request, body, task, group_id):
    from backend.files.service import require_references
    fields(body, required=("title", "stage", "text", "file_ids", "contributions"))
    attachments = ids(body["file_ids"], "file_ids")
    require_references(request, attachments, task["class_id"], "submission")
    stage = option(body["stage"], "stage", STAGES)
    if stage is None:
        raise ApiError(400, "VALIDATION_ERROR", "请选择提交阶段")
    contributions = body["contributions"]
    if not isinstance(contributions, list) or len(contributions) > 100:
        raise ApiError(400, "VALIDATION_ERROR", "贡献记录无效")
    output = []
    for item in contributions:
        if not isinstance(item, dict):
            raise ApiError(400, "VALIDATION_ERROR", "贡献记录无效")
        fields(item, required=("collaborator_ids", "stage", "text", "file_id", "occurred_at"),
               optional=("author_id",))
        if item.get("author_id", request.user["id"]) != request.user["id"]:
            raise ApiError(400, "VALIDATION_ERROR", "贡献作者须为本人")
        collaborators = ids(item["collaborator_ids"], "collaborator_ids")
        for collaborator in collaborators:
            member = target_student(request.db, task, collaborator)
            if member["group_id"] != group_id:
                raise not_found()
        file_id = item["file_id"]
        if file_id is not None and file_id not in attachments:
            raise not_found()
        item_stage = option(item["stage"], "stage", STAGES)
        if item_stage is None:
            raise ApiError(400, "VALIDATION_ERROR", "贡献阶段无效")
        output.append({"id": new_id(), "author_id": request.user["id"],
                       "collaborator_ids": collaborators, "stage": item_stage,
                       "text": text(item["text"], "text"), "file_id": file_id,
                       "occurred_at": timestamp(item["occurred_at"], "occurred_at"), "confirmed": False})
    return {"title": label(body["title"], "title"), "stage": stage,
            "text": text(body["text"], "text"), "file_ids": attachments, "contributions": output}

def append(request, submission, task, body):
    member = target_student(request.db, task, request.user["id"])
    value = validate(request, body, task, member["group_id"])
    version = {**value, "id": new_id(), "submission_id": submission["id"],
               "author_id": request.user["id"], "created_at": utc_now()}
    request.db.execute("INSERT INTO submission_versions VALUES (?,?,?,?)",
                       (version["id"], submission["id"], version["created_at"], encode(version)))
    submission.update(value, version_id=version["id"], updated_at=version["created_at"])
    save(request.db, "learning_submissions", submission)
    return version

def create(request):
    task = task_access(request, request.body.get("task_id"))
    member = target_student(request.db, task, request.user["id"])
    fields(request.body, required=("task_id", "title", "stage", "text", "file_ids", "contributions"))
    def operation():
        now = utc_now()
        value = {"id": new_id(), "task_id": task["id"], "student_id": request.user["id"],
                 "created_at": now}
        request.db.execute("INSERT INTO learning_submissions VALUES (?,?,?,?,?)",
                           (value["id"], task["id"], request.user["id"], now, encode(value)))
        body = {k: v for k, v in request.body.items() if k != "task_id"}
        append(request, value, task, body)
        return {"submission": value}
    return Response(replay(request, operation), 201)

def versions(request, submission_id):
    submission, task = access(request, submission_id)
    if submission["student_id"] != request.user["id"]:
        raise not_found()
    return Response(replay(request, lambda: {
        "submission": submission, "version": append(request, submission, task, request.body)
    }), 201)

def get(request, submission_id):
    submission, _ = access(request, submission_id)
    versions = [json.loads(r[0]) for r in request.db.execute(
        "SELECT payload FROM submission_versions WHERE submission_id=? ORDER BY created_at,id", (submission_id,))]
    return {"submission": submission, "versions": versions}

def all_submissions(request):
    task = task_access(request, request.query.get("task_id"))
    if request.user["role"] == "teacher":
        task_access(request, task["id"], author=True)
    student = request.query.get("student_id")
    if request.user["role"] == "student":
        if student and student != request.user["id"]:
            raise not_found()
        student = request.user["id"]
    if student:
        target_student(request.db, task, student)
    values = [json.loads(r[0]) for r in request.db.execute(
        "SELECT payload FROM learning_submissions WHERE task_id=? ORDER BY created_at,id", (task["id"],))]
    return listing(request, [v for v in values if not student or v["student_id"] == student])

def confirm(request, submission_id, contribution_id):
    submission, _ = access(request, submission_id, author=True)
    fields(request.body, required=("confirmed",))
    confirmed = flag(request.body["confirmed"], "confirmed")
    for row in request.db.execute("SELECT id,payload FROM submission_versions WHERE submission_id=?", (submission_id,)):
        version = json.loads(row["payload"])
        for item in version["contributions"]:
            if item["id"] == contribution_id:
                item.update(confirmed=confirmed, confirmed_by=request.user["id"], confirmed_at=utc_now())
                save(request.db, "submission_versions", version)
                if submission["version_id"] == version["id"]:
                    submission["contributions"] = version["contributions"]
                    save(request.db, "learning_submissions", submission)
                return {"contribution": item}
    raise not_found()

def register(router):
    router.add("GET", "/submissions", all_submissions, roles=("teacher", "student"))
    router.add("POST", "/submissions", create, roles=("student",))
    router.add("GET", "/submissions/{submission_id}", get, roles=("teacher", "student"))
    router.add("POST", "/submissions/{submission_id}/versions", versions, roles=("student",))
    router.add("PATCH", "/submissions/{submission_id}/contributions/{contribution_id}", confirm, roles=("teacher",))
