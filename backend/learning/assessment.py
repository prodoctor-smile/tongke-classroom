import json
from backend.core.http import ApiError, not_found
from backend.core.values import fields, utc_now, resource_id
from .common import encode, text, score, listing, task_access, target_student

def validated_scores(task, values):
    if not isinstance(values, list):
        raise ApiError(400, "VALIDATION_ERROR", "评分项目无效")
    dimensions = {d["id"]: d for d in task["rubric"]["dimensions"]}
    scores = []
    seen = set()
    for item in values:
        if not isinstance(item, dict):
            raise ApiError(400, "VALIDATION_ERROR", "评分项目无效")
        fields(item, required=("dimension_id", "score"))
        key = item["dimension_id"]
        if not isinstance(key, str) or key not in dimensions or key in seen:
            raise ApiError(400, "VALIDATION_ERROR", "评分维度无效或重复")
        seen.add(key)
        scores.append({"dimension_id": key, "score": score(item["score"], "score", dimensions[key]["max_score"])})
    if seen != set(dimensions):
        raise ApiError(400, "VALIDATION_ERROR", "请填写全部评分维度")
    return scores

def edit(request, task_id, student_id):
    task = task_access(request, task_id, author=True)
    target_student(request.db, task, student_id)
    fields(request.body, required=("rubric_version_id", "scores", "comment"))
    if request.body["rubric_version_id"] != task["rubric_version_id"]:
        raise ApiError(409, "CONFLICT", "评分标准版本不一致")
    scores = validated_scores(task, request.body["scores"])
    value = {"task_id": task_id, "student_id": student_id, "teacher_id": request.user["id"],
             "rubric_version_id": task["rubric_version_id"], "scores": scores,
             "total_score": sum(s["score"] for s in scores), "comment": text(request.body["comment"], "comment"),
             "status": "draft", "published_at": None}
    request.db.execute("INSERT INTO learning_assessments VALUES (?,?,?) ON CONFLICT(task_id,student_id) "
                       "DO UPDATE SET payload=excluded.payload", (task_id, student_id, encode(value)))
    return {"assessment": value}

def publish(request, task_id, student_id):
    fields(request.body)
    task = task_access(request, task_id, author=True)
    target_student(request.db, task, student_id)
    if task["status"] != "published":
        raise ApiError(409, "CONFLICT", "请先发布任务")
    row = request.db.execute("SELECT payload FROM learning_assessments WHERE task_id=? AND student_id=?",
                             (task_id, student_id)).fetchone()
    if row is None:
        raise not_found()
    value = json.loads(row[0])
    if value["rubric_version_id"] != task["rubric_version_id"]:
        raise ApiError(409, "CONFLICT", "评分标准已更新，请按当前标准重新评分")
    try:
        scores = validated_scores(task, value["scores"])
    except ApiError as error:
        raise ApiError(409, "CONFLICT", "评分内容与当前标准不一致，请重新评分") from error
    if value["status"] == "draft":
        value.update(scores=scores, total_score=sum(item["score"] for item in scores),
                     status="published", published_at=utc_now())
        request.db.execute("UPDATE learning_assessments SET payload=? WHERE task_id=? AND student_id=?",
                           (encode(value), task_id, student_id))
    return {"assessment": value}

def all_assessments(request):
    task_id = request.query.get("task_id")
    student_id = request.query.get("student_id")
    if not task_id and not student_id:
        raise ApiError(400, "VALIDATION_ERROR", "请选择任务或本人")
    if request.user["role"] == "student":
        if student_id and student_id != request.user["id"]:
            raise not_found()
        student_id = request.user["id"]
    if task_id:
        task = task_access(request, task_id, author=request.user["role"] == "teacher")
        if student_id:
            target_student(request.db, task, student_id)
    elif student_id != request.user["id"]:
        raise not_found()
    values = []
    for row in request.db.execute("SELECT payload FROM learning_assessments ORDER BY task_id,student_id"):
        value = json.loads(row[0])
        if task_id and value["task_id"] != task_id or student_id and value["student_id"] != student_id:
            continue
        if request.user["role"] == "student":
            if value["status"] != "published":
                continue
            task = task_access(request, value["task_id"])
            if value["rubric_version_id"] != task["rubric_version_id"]:
                continue
        values.append(value)
    return listing(request, values)

def register(router):
    router.add("GET", "/assessments", all_assessments, roles=("teacher", "student"))
    router.add("PUT", "/assessments/{task_id}/{student_id}", edit, roles=("teacher",))
    router.add("POST", "/assessments/{task_id}/{student_id}/publish", publish, roles=("teacher",))
