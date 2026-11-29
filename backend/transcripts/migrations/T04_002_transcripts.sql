CREATE TABLE transcript_segments (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    speaker_key TEXT NOT NULL,
    start_ms INTEGER NOT NULL CHECK(start_ms >= 0),
    end_ms INTEGER NOT NULL CHECK(end_ms > start_ms),
    text TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('manual','sample')),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    updated_at TEXT NOT NULL,
    FOREIGN KEY (session_id, group_id) REFERENCES capture_groups(session_id, group_id)
) STRICT;

CREATE INDEX transcript_segments_by_scope ON transcript_segments(session_id, group_id, start_ms, id);
CREATE INDEX transcript_segments_by_speaker ON transcript_segments(session_id, group_id, speaker_key);

CREATE TABLE transcript_revisions (
    segment_id TEXT NOT NULL REFERENCES transcript_segments(id),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    previous TEXT,
    current TEXT NOT NULL,
    changed_by TEXT NOT NULL REFERENCES accounts(id),
    changed_at TEXT NOT NULL,
    PRIMARY KEY (segment_id, revision)
) STRICT;

CREATE TABLE transcript_speakers (
    session_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    speaker_key TEXT NOT NULL,
    student_id TEXT,
    revision INTEGER NOT NULL DEFAULT 0 CHECK(revision >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, group_id, speaker_key),
    FOREIGN KEY (session_id, group_id) REFERENCES capture_groups(session_id, group_id),
    FOREIGN KEY (session_id, group_id, student_id)
        REFERENCES capture_members(session_id, group_id, student_id)
) STRICT;

CREATE TABLE transcript_speaker_revisions (
    session_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    speaker_key TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision >= 1),
    previous_student_id TEXT REFERENCES accounts(id),
    student_id TEXT REFERENCES accounts(id),
    changed_by TEXT NOT NULL REFERENCES accounts(id),
    changed_at TEXT NOT NULL,
    PRIMARY KEY (session_id, group_id, speaker_key, revision),
    FOREIGN KEY (session_id, group_id, speaker_key)
        REFERENCES transcript_speakers(session_id, group_id, speaker_key)
) STRICT;
