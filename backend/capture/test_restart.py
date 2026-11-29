from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
import unittest

from backend.auth.accounts import initialize_admin
from backend.capture import lifecycle as life
from backend.core.app import MIGRATION_DIRS, create_app
from backend.core.db import Database

from .fixtures import CaptureScenario


class RestartTests(CaptureScenario):
    def at(self, offset):
        return life.format_time(self.wall_origin + timedelta(seconds=offset))

    def test_p3_cli_process_restart_preserves_deadline_and_segment_acknowledgement(self):
        self.wall_origin = datetime.now(timezone.utc)
        sid = self.create_session(-1, 7)["id"]
        cancelled = self.create_session(20, 40)["id"]
        self.expect(self.owner, "POST", f"/sessions/{cancelled}/cancel", 200, {})
        self.expect(self.owner, "POST", f"/sessions/{cancelled}/start", 409, {})
        session_path = f"/sessions/{sid}"
        start = self.give_permission(sid)
        offset = life.elapsed_ms(self.at(-1), start)
        wav = self.tone()
        sleep(0.03)
        initial = self.upload(sid, 0, offset, offset + 1, wav)["segment"]
        self.restart()
        running = self.expect(self.owner, "GET", session_path, 200)["session"]
        self.assertEqual((running["status"], running["started_at"]), ("running", self.at(-1)))
        self.assertEqual(self.upload(sid, 0, offset, offset + 1, wav, expected=200)["segment"], initial)

        now = (datetime.now(timezone.utc) - self.wall_origin).total_seconds()
        missed_end = now + 2
        missed = self.create_session(now + 1, missed_end)["id"]
        self.stop_server()
        wake_at = self.wall_origin + timedelta(seconds=max(7, missed_end) + 0.04)
        sleep(max(0, (wake_at - datetime.now(timezone.utc)).total_seconds()))
        self.start_server()
        self.update_clients()
        ended = self.expect(self.owner, "GET", session_path, 200)["session"]
        self.assertEqual((ended["status"], ended["started_at"], ended["ended_at"]),
                         ("ended", self.at(-1), self.at(7)))
        expired = self.expect(self.owner, "GET", f"/sessions/{missed}", 200)["session"]
        self.assertEqual((expired["status"], expired["started_at"], expired["ended_at"]),
                         ("ended", None, self.at(missed_end)))
        self.assertEqual(self.upload(sid, 0, offset, offset + 1, wav, expected=200)["segment"], initial)
        self.assertEqual(self.quota(), (len(wav), 0))
        route = f"/files/{initial['file_id']}/content"
        self.assertEqual(self.raw(self.owner, "GET", route)[2], wav)

    def restart(self):
        self.stop_server()
        self.start_server()
        self.update_clients()

    def update_clients(self):
        for client in (self.admin, self.owner, self.other, self.s1, self.s2):
            client.port = self.port


class MigrationTests(unittest.TestCase):
    def test_p3_upgrades_existing_database_on_start(self):
        with TemporaryDirectory(prefix=".t04-upgrade-", dir=Path(__file__).resolve().parent) as directory:
            old = Database(directory)
            old.migrate(MIGRATION_DIRS[:-2])
            account = initialize_admin(old, "fictional.upgrade", "Fictional administrator", "fictional-upgrade-key")
            with old.transaction() as db:
                prior = dict(db.execute("SELECT name,checksum FROM schema_migrations").fetchall())
            upgraded = create_app(directory, secure_cookie=False)
            with upgraded.database.transaction() as db:
                current = dict(db.execute("SELECT name,checksum FROM schema_migrations").fetchall())
                self.assertEqual({name: current[name] for name in prior}, prior)
                self.assertEqual(set(current) - set(prior), {"T04_001_capture.sql", "T04_002_transcripts.sql"})
                self.assertEqual(db.execute("SELECT login FROM accounts WHERE id=?", (account["id"],))
                                 .fetchone()["login"], "fictional.upgrade")
                self.assertEqual(db.execute("SELECT count(*) FROM capture_sessions").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM transcript_segments").fetchone()[0], 0)
