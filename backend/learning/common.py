from datetime import datetime, timezone
import hashlib
import json
import math

from backend.classrooms.permissions import require_class_access
from backend.core.http import ApiError, not_found, forbidden
from backend.core.values import invalid_field, page_number, resource_id

def encode(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (ValueError, TypeError) as error:
        raise invalid_field("body") from error

def text(value, field, maximum=10000):
    if not isinstance(value, str) or len(value) > maximum:
        raise invalid_field(field)
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise invalid_field(field) from error
    return value

def ids(value, field):
    if not isinstance(value, list) or len(value) > 100:
        raise invalid_field(field)
    result = [resource_id(item, field) for item in value]
    if len(set(result)) != len(result):
        raise invalid_field(field)
    return result

def timestamp(value, field, nullable=False):
    if nullable and value is None:
        return None
    if not isinstance(value, str):
        raise invalid_field(field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError) as error:
        raise invalid_field(field) from error

def score(value, field, maximum):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise invalid_field(field)
    return value

def listing(request, values):
    limit = page_number(request.query.get("limit", "50"), "limit", 1, 100)
    offset = page_number(request.query.get("offset", "0"), "offset", 0, 9007199254740991)
    return {"items": values[offset:offset + limit], "limit": limit, "offset": offset, "total": len(values)}

def load(db, table, identifier):
    resource_id(identifier, "id")
    row = db.execute(f"SELECT payload FROM {table} WHERE id = ?", (identifier,)).fetchone()
    if row is None:
        raise not_found()
    return json.loads(row["payload"])

def save(db, table, value):
    db.execute(f"UPDATE {table} SET payload = ? WHERE id = ?", (encode(value), value["id"]))

def task_access(request, task_id, *, author=False):
    task = load(request.db, "learning_tasks", task_id)
    classroom = require_class_access(request.db, request.user, task["class_id"])
    if request.user["role"] == "student":
        if task["status"] != "published" or (
            task["group_ids"] and classroom["group_id"] not in task["group_ids"]
        ):
            raise not_found()
    if author and task["author_id"] != request.user["id"]:
        raise forbidden()
    return task

def target_student(db, task, student_id):
    resource_id(student_id, "student_id")
    row = db.execute("SELECT * FROM class_students WHERE student_id = ? AND class_id = ?",
                     (student_id, task["class_id"])).fetchone()
    if row is None or (task["group_ids"] and row["group_id"] not in task["group_ids"]):
        raise not_found()
    return row

def replay(request, operation):
    key = request.environ.get("HTTP_IDEMPOTENCY_KEY", "")
    if not 1 <= len(key) <= 128 or not key.isascii() or not key.isprintable():
        raise invalid_field("Idempotency-Key")
    route = request.environ["PATH_INFO"]
    digest = hashlib.sha256(encode(request.body).encode()).hexdigest()
    params = (request.user["id"], route, key)
    row = request.db.execute(
        "SELECT * FROM learning_replays WHERE user_id=? AND route=? AND key=?", params
    ).fetchone()
    if row:
        if row["digest"] != digest:
            raise ApiError(409, "CONFLICT", "重试内容与原请求不一致")
        return json.loads(row["payload"])
    result = operation()
    request.db.execute("INSERT INTO learning_replays VALUES (?,?,?,?,?)",
                       (*params, digest, encode(result)))
    return result
