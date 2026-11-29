import os
from pathlib import Path

from backend.auth import admin, routes as auth
from backend.classrooms import routes as classrooms
from backend.capture import lifecycle as capture_lifecycle, media as capture_media, sessions as capture_sessions
from backend.transcripts import archive as transcripts

from backend.learning import tasks, submissions, assessment, feedback, reports
from backend.files import service as files

from .db import Database
from .values import utc_now

MIGRATION_DIRS = (
    Path(__file__).with_name("migrations"),
    Path(__file__).parents[1] / "learning" / "migrations",
    Path(__file__).parents[1] / "files" / "migrations",
    Path(__file__).parents[1] / "capture" / "migrations",
    Path(__file__).parents[1] / "transcripts" / "migrations",
)

def default_data_dir():
    return Path(os.environ.get("TONGKE_DATA_DIR") or Path(__file__).with_name(".local"))

def health(_request):
    return {"status": "ok", "server_now": utc_now()}

def create_app(data_dir=None, *, secure_cookie=True):
    db = Database(default_data_dir() if data_dir is None else data_dir)
    db.migrate(MIGRATION_DIRS)
    files.recover(db)
    capture_lifecycle.advance_due(db)
    router = capture_lifecycle.CaptureRouter(db, auth.authenticate, secure_cookie=secure_cookie)
    router.add("GET", "/health", health, public=True)
    auth.register(router)
    admin.register(router)
    classrooms.register(router)
    capture_media.register_file_routes(router)
    for module in (tasks, submissions, assessment, feedback, reports, capture_sessions, capture_media, transcripts):
        module.register(router)
    return router
