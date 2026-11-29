import csv
import io

from backend.core.values import fields, invalid_field, option
from backend.files.service import BinaryResponse
from backend.learning.common import encode

from . import segments, speakers

EXPORT_FIELDS = ("id", "session_id", "group_id", "speaker_key", "student_id", "speaker_display_name",
                 "start_ms", "end_ms", "text", "source", "revision", "updated_at")


def csv_cell(value):
    if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + value
    if isinstance(value, str) and value[:1] in ("\t", "\r", "\n"):
        return "'" + value
    return value


def export(request):
    query = request.query
    fields(query, required=("session_id", "group_id", "format"))
    session, group_id = segments.scope(request, query, require_group=True)
    kind = option(query.get("format"), "format", ("csv", "json"))
    if kind is None:
        raise invalid_field("format")
    rows = request.db.execute(
        segments.SEGMENT_SELECT + " WHERE t.session_id=? AND t.group_id=? ORDER BY t.start_ms,t.id",
        (session["id"], group_id),
    ).fetchall()
    if kind == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(EXPORT_FIELDS)
        writer.writerows([csv_cell(row[key]) for key in EXPORT_FIELDS] for row in rows)
        payload = buffer.getvalue().encode("utf-8-sig")
        content_type = "text/csv; charset=utf-8"
    else:
        payload = encode({"segments": [dict(row) for row in rows]}).encode("utf-8")
        content_type = "application/json; charset=utf-8"
    return BinaryResponse([payload], content_type, headers=[
        ("Content-Disposition", f'attachment; filename="transcript.{kind}"'),
        ("Content-Length", str(len(payload))),
    ])


def register(router):
    teacher = ("teacher",)
    router.add("GET", "/transcripts", segments.list_segments, roles=teacher)
    router.add("POST", "/transcripts/import", segments.import_segments, roles=teacher)
    router.add("PATCH", "/transcripts/{segment_id}", segments.edit, roles=teacher)
    router.add("GET", "/transcripts/{segment_id}/history", segments.history, roles=teacher)
    router.add("GET", "/transcripts/export", export, roles=teacher)
    router.add("GET", "/transcripts/speaker-candidates/{session_id}/{group_id}", speakers.candidates, roles=teacher)
    router.add("GET", speakers.GROUP_PATH, speakers.list_links, roles=teacher)
    router.add("PUT", speakers.LINK_PATH, speakers.put_link, roles=teacher)
    router.add("GET", speakers.LINK_PATH + "/history", speakers.history, roles=teacher)
