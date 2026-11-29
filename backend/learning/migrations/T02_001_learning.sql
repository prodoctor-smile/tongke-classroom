CREATE TABLE learning_tasks (
 id TEXT PRIMARY KEY, class_id TEXT NOT NULL REFERENCES classes(id),
 author_id TEXT NOT NULL REFERENCES accounts(id), created_at TEXT NOT NULL,
 payload TEXT NOT NULL
) STRICT;
CREATE INDEX tasks_by_class ON learning_tasks(class_id,created_at,id);
CREATE TABLE rubric_versions (
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES learning_tasks(id),
 payload TEXT NOT NULL, created_at TEXT NOT NULL
) STRICT;
CREATE TABLE learning_submissions (
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES learning_tasks(id),
 student_id TEXT NOT NULL REFERENCES accounts(id), created_at TEXT NOT NULL,
 payload TEXT NOT NULL
) STRICT;
CREATE INDEX submissions_by_task ON learning_submissions(task_id,student_id);
CREATE TABLE submission_versions (
 id TEXT PRIMARY KEY, submission_id TEXT NOT NULL REFERENCES learning_submissions(id),
 created_at TEXT NOT NULL, payload TEXT NOT NULL
) STRICT;
CREATE TABLE learning_guidance (
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES learning_tasks(id),
 created_at TEXT NOT NULL, payload TEXT NOT NULL
) STRICT;
CREATE TABLE learning_assessments (
 task_id TEXT NOT NULL REFERENCES learning_tasks(id),
 student_id TEXT NOT NULL REFERENCES accounts(id), payload TEXT NOT NULL,
 PRIMARY KEY(task_id,student_id)
) STRICT;
CREATE TABLE learning_feedback (
 id TEXT PRIMARY KEY, class_id TEXT NOT NULL REFERENCES classes(id),
 student_id TEXT NOT NULL REFERENCES accounts(id), created_at TEXT NOT NULL,
 payload TEXT NOT NULL
) STRICT;
CREATE TABLE learning_replays (
 user_id TEXT NOT NULL REFERENCES accounts(id), route TEXT NOT NULL,
 key TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(user_id,route,key)
) STRICT;
