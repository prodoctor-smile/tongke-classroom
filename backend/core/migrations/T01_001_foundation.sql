CREATE TABLE accounts (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('admin', 'teacher', 'student')),
    login TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE UNIQUE INDEX one_admin ON accounts(role) WHERE role = 'admin';

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
) STRICT;

CREATE INDEX sessions_by_account ON sessions(account_id);
CREATE INDEX sessions_by_expiry ON sessions(expires_at);

CREATE TABLE platform_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    teacher_limit INTEGER NOT NULL CHECK (teacher_limit BETWEEN 0 AND 1000)
) STRICT;

INSERT INTO platform_settings (id, teacher_limit) VALUES (1, 6);

CREATE TABLE teacher_quotas (
    teacher_id TEXT PRIMARY KEY REFERENCES accounts(id),
    student_limit INTEGER NOT NULL CHECK (student_limit BETWEEN 0 AND 1000),
    storage_limit_bytes INTEGER NOT NULL CHECK (storage_limit_bytes BETWEEN 0 AND 1000000000000000),
    storage_used_bytes INTEGER NOT NULL DEFAULT 0 CHECK (storage_used_bytes >= 0),
    storage_reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK (storage_reserved_bytes >= 0),
    CHECK (storage_used_bytes + storage_reserved_bytes <= storage_limit_bytes)
) STRICT;

CREATE TABLE classes (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE class_teachers (
    class_id TEXT NOT NULL REFERENCES classes(id),
    teacher_id TEXT NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (class_id, teacher_id)
) STRICT;

CREATE INDEX teacher_classes ON class_teachers(teacher_id, class_id);

CREATE TABLE class_groups (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id),
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (class_id, name),
    UNIQUE (id, class_id)
) STRICT;

CREATE TABLE class_students (
    student_id TEXT PRIMARY KEY REFERENCES accounts(id),
    class_id TEXT NOT NULL REFERENCES classes(id),
    group_id TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES accounts(id),
    FOREIGN KEY (group_id, class_id) REFERENCES class_groups(id, class_id)
) STRICT;

CREATE INDEX students_by_creator ON class_students(created_by);
CREATE INDEX students_by_class_group ON class_students(class_id, group_id);

CREATE TABLE class_invitations (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id),
    teacher_id TEXT NOT NULL REFERENCES accounts(id),
    invited_by TEXT NOT NULL REFERENCES accounts(id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted')),
    created_at TEXT NOT NULL,
    accepted_at TEXT,
    CHECK ((status = 'accepted') = (accepted_at IS NOT NULL)),
    UNIQUE (class_id, teacher_id)
) STRICT;

CREATE INDEX invitations_by_teacher ON class_invitations(teacher_id, status);
