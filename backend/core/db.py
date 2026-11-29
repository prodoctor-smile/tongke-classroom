from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.path = self.data_dir / "tongke.sqlite3"

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def transaction(self, *, write=False):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self, migration_dirs):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        connection = self.connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
        finally:
            connection.close()

        with self.transaction(write=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    name TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL
                ) STRICT
            """)
            names = set()
            for directory in migration_dirs:
                for path in sorted(directory.glob("*.sql")):
                    if path.name in names:
                        raise RuntimeError(f"Duplicate migration name: {path.name}")
                    names.add(path.name)
                    self.apply_migration(db, path)

    @staticmethod
    def apply_migration(db, path):
        sql = path.read_text(encoding="utf-8")
        checksum = sha256(sql.encode("utf-8")).hexdigest()
        applied = db.execute(
            "SELECT checksum FROM schema_migrations WHERE name = ?", (path.name,)
        ).fetchone()
        if applied:
            if applied["checksum"] != checksum:
                raise RuntimeError(f"Applied migration was modified: {path.name}")
            return

        statement = ""
        for line in sql.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        if statement.strip():
            raise RuntimeError(f"Incomplete SQL statement: {path.name}")
        db.execute(
            "INSERT INTO schema_migrations (name, checksum) VALUES (?, ?)",
            (path.name, checksum),
        )
