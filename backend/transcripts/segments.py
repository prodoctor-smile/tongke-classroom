import json

from backend.core.http import Response, not_found
from backend.core.values import fields, invalid_field, new_id, number, option, paginate, resource_id
from backend.learning.common import encode, replay, text

from backend.capture import lifecycle as life

SOURCES = ("manual", "sample")
SEGMENT_SELECT = """
    SELECT t.*,l.student_id,m.display_name AS speaker_display_name
    FROM transcript_segments AS t
    LEFT JOIN transcript_speakers AS l ON l.session_id=t.session_id AND l.group_id=t.group_id
        AND l.speaker_key=t.speaker_key
    LEFT JOIN capture_members AS m ON m.session_id=l.session_id AND m.group_id=l.group_id
        AND m.student_id=l.student_id
"""


def speaker_key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 80 or not value.isprintable() or (
        value != value.strip() or value in (".", "..") or "/" in value or "\\" in value
    ):
        raise invalid_field("speaker_key")
    return value


def scope(request, query, *, require_group=False):
    session_id = resource_id(query.get("session_id"), "session_id")
    row, _ = life.access(request, session_id, owner=True)
    group_id = query.get("group_id")
    if group_id is not None or require_group:
        life.require_group(request.db, session_id, group_id)
    return row, group_id


def get_segment(request, segment_id):
    resource_id(segment_id, "segment_id")
    row = request.db.execute(SEGMENT_SELECT + " WHERE t.id=?", (segment_id,)).fetchone()
    if row is None:
        raise not_found()
    scope(request, dict(row), require_group=True)
    return row


def values(body, session, now):
    start = number(body["start_ms"], "start_ms", life.MAX_WINDOW_MS)
    end = number(body["end_ms"], "end_ms", life.MAX_WINDOW_MS)
    if not session["started_at"]:
        raise life.conflict("会话尚未开始，无法设置文字时间标记", "SESSION_NOT_STARTED")
    limit = life.elapsed_ms(session["started_at"], session["ended_at"] or min(now, session["scheduled_end_at"]))
    if not start < end <= limit:
        raise invalid_field("end_ms")
    content = text(body["text"], "text", 8000)
    if not content.strip():
        raise invalid_field("text")
    return {"start_ms": start, "end_ms": end, "text": content}


def list_segments(request):
    query = request.query
    fields(query, required=("session_id",), optional=("group_id", "q", "speaker_key", "limit", "offset"))
    session, group_id = scope(request, query)
    q = text(query.get("q", ""), "q", 200).strip()
    speaker = speaker_key(query["speaker_key"]) if "speaker_key" in query else None
    params = (session["id"], group_id, group_id)
    result = paginate(request, SEGMENT_SELECT + """
        WHERE t.session_id=? AND (? IS NULL OR t.group_id=?)
        AND (?='' OR instr(lower(t.text),lower(?))>0) AND (? IS NULL OR t.speaker_key=?)
    """, (*params, q, q, speaker, speaker), order="t.start_ms,t.id")
    has_text, has_media = request.db.execute("""
        SELECT EXISTS(SELECT 1 FROM transcript_segments WHERE session_id=?1 AND (?2 IS NULL OR group_id=?3)),
               EXISTS(SELECT 1 FROM capture_segments WHERE session_id=?1 AND (?2 IS NULL OR group_id=?3))
    """, params).fetchone()
    result.update(archive_status="available" if has_text else "not_imported", media_available=bool(has_media))
    return result


def import_segments(request):
    body = request.body
    fields(body, required=("session_id", "group_id", "source", "segments"))
    session, group_id = scope(request, body, require_group=True)
    now = life.utc_now()
    session = life.advance_session(request.db, session, now)
    source = option(body["source"], "source", SOURCES)
    if source is None:
        raise invalid_field("source")
    segments = body["segments"]
    if not isinstance(segments, list) or not 1 <= len(segments) <= 100:
        raise invalid_field("segments")

    def insert():
        result = []
        for segment in segments:
            if not isinstance(segment, dict):
                raise invalid_field("segments")
            fields(segment, required=("speaker_key", "text", "start_ms", "end_ms"))
            key = speaker_key(segment["speaker_key"])
            content = values(segment, session, now)
            identifier = new_id()
            request.db.execute("""
                INSERT INTO transcript_speakers (session_id,group_id,speaker_key,updated_at) VALUES (?,?,?,?)
                ON CONFLICT(session_id,group_id,speaker_key) DO NOTHING
            """, (session["id"], group_id, key, now))
            request.db.execute("""
                INSERT INTO transcript_segments
                (id,session_id,group_id,speaker_key,start_ms,end_ms,text,source,revision,updated_at)
                VALUES (?,?,?,?,?,?,?,?,1,?)
            """, (identifier, session["id"], group_id, key,
                  content["start_ms"], content["end_ms"], content["text"], source, now))
            log_revision(request, identifier, 1, None, content, now)
            result.append(dict(get_segment(request, identifier)))
        return {"segments": result}

    return Response(replay(request, insert), 201)


def snapshot(row):
    return {key: row[key] for key in ("start_ms", "end_ms", "text")}


def log_revision(request, identifier, revision, previous, current, now):
    request.db.execute("""
        INSERT INTO transcript_revisions (segment_id,revision,previous,current,changed_by,changed_at)
        VALUES (?,?,?,?,?,?)
    """, (identifier, revision, encode(previous) if previous is not None else None,
          encode(current), request.user["id"], now))


def edit(request, segment_id):
    body = request.body
    fields(body, required=("revision",), optional=("text", "start_ms", "end_ms"))
    if not set(body) & {"text", "start_ms", "end_ms"}:
        raise invalid_field("text")
    row = get_segment(request, segment_id)
    revision = number(body["revision"], "revision", 9_007_199_254_740_991)
    if revision != row["revision"]:
        raise life.conflict("此段文字已更新，请读取最新版本", "REVISION_CONFLICT")
    session = life.lookup(request.db, row["session_id"])
    now = life.utc_now()
    session = life.advance_session(request.db, session, now)
    previous = snapshot(row)
    current = values(previous | body, session, now)
    if current != previous:
        request.db.execute("""
            UPDATE transcript_segments SET start_ms=?,end_ms=?,text=?,revision=?,updated_at=? WHERE id=?
        """, (current["start_ms"], current["end_ms"], current["text"], revision + 1, now, segment_id))
        log_revision(request, segment_id, revision + 1, previous, current, now)
    return {"segment": dict(get_segment(request, segment_id))}


def history(request, segment_id):
    fields(request.query, optional=("limit", "offset"))
    get_segment(request, segment_id)

    def serialize(row):
        result = dict(row)
        result["previous"] = json.loads(row["previous"]) if row["previous"] is not None else None
        result["current"] = json.loads(row["current"])
        return result

    return paginate(request, "SELECT * FROM transcript_revisions WHERE segment_id=?", (segment_id,),
                    order="revision", serialize=serialize)
