CREATE TABLE stored_files (
 id TEXT PRIMARY KEY, class_id TEXT NOT NULL REFERENCES classes(id),
 owner_id TEXT NOT NULL REFERENCES accounts(id), quota_teacher_id TEXT NOT NULL REFERENCES accounts(id),
 name TEXT NOT NULL, content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL CHECK(size_bytes>=0),
 purpose TEXT NOT NULL CHECK(purpose IN ('material','submission','capture')),
 status TEXT NOT NULL CHECK(status IN ('uploading','ready','failed')),
 created_at TEXT NOT NULL, lease_until INTEGER NOT NULL,
 key TEXT NOT NULL, signature TEXT NOT NULL, digest TEXT,
 UNIQUE(owner_id,key)
) STRICT;
