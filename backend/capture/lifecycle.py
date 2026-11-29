from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from backend.classrooms.permissions import require_class_access
from backend.core.http import ApiError, forbidden, not_found
from backend.core.router import Router
from backend.core.values import invalid_field, resource_id, utc_now
from backend.learning.common import timestamp

MODES = ("audio", "audiovisual", "preview")
STATES = ("scheduled", "running", "ended", "cancelled", "failed")
MAX_WINDOW_MS = 24 * 60 * 60 * 1000
SUPPLEMENT_PERIOD = timedelta(hours=24)
STALE_MS = 30_000
ZONE_NAMES = available_timezones()
DUE = """status IN ('scheduled','running') AND
         (scheduled_end_at<=? OR (status='scheduled' AND auto_start=1 AND scheduled_start_at<=?))"""


def conflict(message, reason):
    return ApiError(409, "CONFLICT", message, {"reason": reason})


def parse_time(value):
    return datetime.fromisoformat(value)


def format_time(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def elapsed_ms(start, end):
    delta = parse_time(end) - parse_time(start)
    return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000


def time_point(value, field):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})", value
    ):
        raise invalid_field(field)
    return timestamp(value, field)


def zone_name(value):
    if not isinstance(value, str) or len(value) > 100 or not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+)*", value
    ):
        raise invalid_field("time_zone")
    if ZONE_NAMES:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as error:
            raise invalid_field("time_zone") from error
    return value


def supplement_until(row):
    end = parse_time(row["ended_at"] or row["scheduled_end_at"])
    return format_time(end + SUPPLEMENT_PERIOD)


def start(db, row, at):
    db.execute("UPDATE capture_sessions SET status='running', started_at=? WHERE id=?", (at, row["id"]))
    db.execute("""
        INSERT INTO capture_members (session_id,group_id,student_id,display_name)
        SELECT g.session_id,g.group_id,s.student_id,a.display_name
        FROM capture_groups AS g
        JOIN class_students AS s ON s.group_id=g.group_id AND s.class_id=?
        JOIN accounts AS a ON a.id=s.student_id AND a.active=1
        WHERE g.session_id=?
    """, (row["class_id"], row["id"]))


def advance_session(db, row, now):
    if row["status"] not in ("scheduled", "running"):
        return row
    if now >= row["scheduled_end_at"]:
        db.execute("UPDATE capture_sessions SET status='ended', ended_at=scheduled_end_at WHERE id=?",
                   (row["id"],))
    elif row["status"] == "scheduled" and row["auto_start"] and now >= row["scheduled_start_at"]:
        start(db, row, row["scheduled_start_at"])
    else:
        return row
    return lookup(db, row["id"])


def advance_due(database):
    now = utc_now()
    with database.transaction() as db:
        due = db.execute(f"SELECT 1 FROM capture_sessions WHERE {DUE} LIMIT 1", (now, now)).fetchone()
    if due:
        with database.transaction(write=True) as db:
            now = utc_now()
            rows = db.execute(f"SELECT * FROM capture_sessions WHERE {DUE}", (now, now)).fetchall()
            for row in rows:
                advance_session(db, row, now)
    return now


class CaptureRouter(Router):
    def handle(self, route, params, environ):
        # Advance before handling enrolment changes as well as capture requests.
        environ["tongke.capture_now"] = advance_due(self.database)
        return super().handle(route, params, environ)


def read_now(request):
    return request.environ["tongke.capture_now"]


def lookup(db, identifier):
    resource_id(identifier, "session_id")
    row = db.execute("SELECT * FROM capture_sessions WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise not_found()
    return row


def access(request, session_id, *, owner=False):
    row = lookup(request.db, session_id)
    classroom = require_class_access(request.db, request.user, row["class_id"])
    if request.user["role"] == "student":
        require_group(request.db, session_id, classroom["group_id"])
    if owner and (request.user["role"] != "teacher" or row["created_by"] != request.user["id"]):
        raise forbidden()
    return row, classroom


def require_group(db, session_id, group_id):
    resource_id(group_id, "group_id")
    group = db.execute("SELECT * FROM capture_groups WHERE session_id=? AND group_id=?",
                       (session_id, group_id)).fetchone()
    if group is None:
        raise not_found()
    return group


def member(db, session_id, group_id, student_id):
    return db.execute(
        "SELECT * FROM capture_members WHERE session_id=? AND group_id=? AND student_id=?",
        (session_id, group_id, student_id),
    ).fetchone()


def group_access(request, session_id, group_id, *, archive=False):
    owner = archive and request.user["role"] == "teacher"
    row, classroom = access(request, session_id, owner=owner)
    group = require_group(request.db, session_id, group_id)
    if request.user["role"] == "student" and (
        group_id != classroom["group_id"] or (row["started_at"] and
        not member(request.db, session_id, group_id, request.user["id"]))
    ):
        raise not_found()
    return row, group


def segment_counts(db, session_id, group_id):
    row = db.execute("""
        SELECT count(*) AS received_count,max(sequence) AS highest_sequence
        FROM capture_segments WHERE session_id=? AND group_id=?
    """, (session_id, group_id)).fetchone()
    return dict(row)


def group_view(db, row, group, now):
    response = {key: group[key] for key in (
        "group_id", "device_status", "upload_status", "error_code",
        "updated_at", "recording_started_at", "final_sequence")}
    response.update(segment_counts(db, row["id"], group["group_id"]))
    if group["final_sequence"] is not None:
        response["missing_count"] = group["final_sequence"] + 1 - response["received_count"]
    else:
        response["missing_count"] = None
    response["connection_stale"] = bool(
        row["status"] == "running" and group["updated_at"] and elapsed_ms(group["updated_at"], now) >= STALE_MS)
    if (group["recording_started_at"] and row["status"] == "ended"
        and response["upload_status"] != "complete" and now > supplement_until(row)):
        response["upload_status"] = "failed"
        response["error_code"] = response["error_code"] or "SUPPLEMENT_EXPIRED"
    return response


def session_view(request, row, classroom, now):
    response = dict(row)
    response["auto_start"] = bool(row["auto_start"])
    response["recording_supported"] = row["mode"] != "preview"
    response["can_manage"] = row["created_by"] == request.user["id"]
    response["supplement_until"] = supplement_until(row) if row["started_at"] else None
    group_id = classroom["group_id"]
    groups = request.db.execute("""
        SELECT g.* FROM capture_groups AS g JOIN class_groups AS c ON c.id=g.group_id
        WHERE g.session_id=? AND (? IS NULL OR g.group_id=?) ORDER BY c.created_at,c.id
    """, (row["id"], group_id, group_id)).fetchall()
    response["group_statuses"] = [group_view(request.db, row, group, now) for group in groups]
    return response
