import csv
import io
import json
from backend.core.http import not_found
from backend.core.values import utc_now, option
from backend.files.service import BinaryResponse
from .common import task_access

def report(request):
    task = task_access(request, request.query.get("task_id"), author=True)
    if task["class_id"] != request.query.get("class_id"):
        raise not_found()
    submissions = [json.loads(r[0]) for r in request.db.execute(
        "SELECT payload FROM learning_submissions WHERE task_id=? ORDER BY created_at,id", (task["id"],))]
    assessments = [json.loads(r[0]) for r in request.db.execute(
        "SELECT payload FROM learning_assessments WHERE task_id=? ORDER BY student_id", (task["id"],))]
    return {"class_id": task["class_id"], "task": task, "submissions": submissions,
            "assessments": [a for a in assessments if a["status"] == "published"
                            and a["rubric_version_id"] == task["rubric_version_id"]],
            "generated_at": utc_now()}

def get(request):
    return {"report": report(request)}

def safe_cell(value):
    value = str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value

def export(request):
    option(request.query.get("format", "csv"), "format", ("csv",))
    value = report(request)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["record_type", "task_id", "student_id", "stage", "title", "text", "score", "comment"])
    for item in value["submissions"]:
        writer.writerow(["submission", item["task_id"], item["student_id"], item["stage"],
                         safe_cell(item["title"]), safe_cell(item["text"]), "", ""])
    for item in value["assessments"]:
        writer.writerow(["assessment", item["task_id"], item["student_id"], "", "", "",
                         item["total_score"], safe_cell(item["comment"])])
    body = output.getvalue().encode("utf-8-sig")
    return BinaryResponse([body], "text/csv; charset=utf-8", headers=[
        ("Content-Length", str(len(body))), ("Content-Disposition", 'attachment; filename="classroom-report.csv"')])

def register(router):
    router.add("GET", "/reports", get, roles=("teacher",))
    router.add("GET", "/reports/export", export, roles=("teacher",))
