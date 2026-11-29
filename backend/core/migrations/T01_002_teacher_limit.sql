CREATE TABLE platform_settings_new (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    teacher_limit INTEGER NOT NULL CHECK (teacher_limit BETWEEN 0 AND 10000)
) STRICT;

INSERT INTO platform_settings_new (id, teacher_limit)
SELECT id, teacher_limit FROM platform_settings;

DROP TABLE platform_settings;
ALTER TABLE platform_settings_new RENAME TO platform_settings;
