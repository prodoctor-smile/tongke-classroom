CREATE TABLE capture_sessions (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id),
    task_id TEXT REFERENCES learning_tasks(id),
    created_by TEXT NOT NULL REFERENCES accounts(id),
    scheduled_start_at TEXT NOT NULL,
    scheduled_end_at TEXT NOT NULL,
    time_zone TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('audio', 'audiovisual', 'preview')),
    auto_start INTEGER NOT NULL CHECK (auto_start IN (0, 1)),
    status TEXT NOT NULL CHECK (status IN ('scheduled', 'running', 'ended', 'cancelled', 'failed')),
    started_at TEXT,
    ended_at TEXT,
    created_at TEXT NOT NULL,
    CHECK (scheduled_end_at > scheduled_start_at),
    CHECK (status != 'running' OR started_at IS NOT NULL)
) STRICT;

CREATE INDEX capture_sessions_class ON capture_sessions(class_id, created_at, id);
CREATE INDEX capture_sessions_start ON capture_sessions(scheduled_start_at) WHERE status='scheduled' AND auto_start=1;
CREATE INDEX capture_sessions_end ON capture_sessions(scheduled_end_at) WHERE status IN ('scheduled','running');

CREATE TABLE capture_groups (
    session_id TEXT NOT NULL REFERENCES capture_sessions(id),
    group_id TEXT NOT NULL REFERENCES class_groups(id),
    device_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (device_status IN ('pending','ready','recording','stopped','denied','failed')),
    upload_status TEXT NOT NULL DEFAULT 'idle'
        CHECK (upload_status IN ('idle','uploading','offline','failed','complete')),
    error_code TEXT,
    updated_at TEXT,
    writer_id TEXT REFERENCES accounts(id),
    recorder_id TEXT,
    recording_started_at TEXT,
    final_sequence INTEGER CHECK (final_sequence >= 0),
    PRIMARY KEY (session_id, group_id),
    CHECK ((writer_id IS NULL) = (recorder_id IS NULL)),
    CHECK (recording_started_at IS NULL OR writer_id IS NOT NULL)
) STRICT;

CREATE TABLE capture_members (
    session_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    student_id TEXT NOT NULL REFERENCES accounts(id),
    display_name TEXT NOT NULL,
    PRIMARY KEY (session_id, group_id, student_id),
    FOREIGN KEY (session_id, group_id) REFERENCES capture_groups(session_id, group_id)
) STRICT;

CREATE TABLE capture_segments (
    session_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence >= 0),
    start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
    end_ms INTEGER NOT NULL CHECK (end_ms > start_ms),
    file_id TEXT NOT NULL UNIQUE REFERENCES stored_files(id),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    content_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, group_id, sequence),
    FOREIGN KEY (session_id, group_id) REFERENCES capture_groups(session_id, group_id)
) STRICT;
