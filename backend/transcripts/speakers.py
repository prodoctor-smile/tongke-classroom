from backend.core.http import not_found
from backend.core.values import fields, number, paginate, resource_id

from backend.capture import lifecycle as life

from .segments import scope, speaker_key

GROUP_PATH = "/transcripts/speaker-links/{session_id}/{group_id}"
LINK_PATH = GROUP_PATH + "/{speaker}"
SELECT = """
    SELECT l.*,m.display_name AS speaker_display_name FROM transcript_speakers AS l
    LEFT JOIN capture_members AS m ON m.session_id=l.session_id AND m.group_id=l.group_id
        AND m.student_id=l.student_id
"""


def validate_scope(request, session_id, group_id):
    scope(request, {"session_id": session_id, "group_id": group_id}, require_group=True)


def wire_key(value):
    # WSGI exposes the UTF-8 bytes of PATH_INFO through Latin-1.
    try:
        value = value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return speaker_key(value)


def get_link(db, session_id, group_id, key):
    row = db.execute(SELECT + " WHERE l.session_id=? AND l.group_id=? AND l.speaker_key=?",
                     (session_id, group_id, key)).fetchone()
    if row is None:
        raise not_found()
    return row


def candidates(request, session_id, group_id):
    fields(request.query, optional=("limit", "offset"))
    validate_scope(request, session_id, group_id)
    return paginate(request, """
        SELECT student_id AS id,display_name FROM capture_members WHERE session_id=? AND group_id=?
    """, (session_id, group_id), order="display_name,id")


def list_links(request, session_id, group_id):
    fields(request.query, optional=("limit", "offset"))
    validate_scope(request, session_id, group_id)
    return paginate(request, SELECT + " WHERE l.session_id=? AND l.group_id=?", (session_id, group_id),
                    order="l.speaker_key")


def put_link(request, session_id, group_id, speaker):
    body = request.body
    fields(body, required=("student_id",), optional=("revision",))
    validate_scope(request, session_id, group_id)
    key = wire_key(speaker)
    row = get_link(request.db, session_id, group_id, key)
    student_id = body["student_id"]
    if student_id is not None:
        resource_id(student_id, "student_id")
        if not life.member(request.db, session_id, group_id, student_id):
            raise not_found()
    revision = row["revision"]
    if "revision" in body and number(body["revision"], "revision", 9_007_199_254_740_991) != revision:
        raise life.conflict("此说话人关联已更新，请读取最新版本", "REVISION_CONFLICT")
    if student_id != row["student_id"]:
        now = life.utc_now()
        request.db.execute("""
            UPDATE transcript_speakers SET student_id=?,revision=?,updated_at=?
            WHERE session_id=? AND group_id=? AND speaker_key=?
        """, (student_id, revision + 1, now, session_id, group_id, key))
        request.db.execute("""
            INSERT INTO transcript_speaker_revisions
            (session_id,group_id,speaker_key,revision,previous_student_id,student_id,changed_by,changed_at)
            VALUES (?,?,?,?,?,?,?,?)
        """, (session_id, group_id, key, revision + 1, row["student_id"], student_id, request.user["id"], now))
    return {"speaker_link": dict(get_link(request.db, session_id, group_id, key))}


def history(request, session_id, group_id, speaker):
    fields(request.query, optional=("limit", "offset"))
    validate_scope(request, session_id, group_id)
    key = wire_key(speaker)
    get_link(request.db, session_id, group_id, key)
    return paginate(request, """
        SELECT * FROM transcript_speaker_revisions WHERE session_id=? AND group_id=? AND speaker_key=?
    """, (session_id, group_id, key), order="revision")
