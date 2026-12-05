"""Settings › Backup: download a backup of Studio, and restore from one
(station_studio/backup.py has what's in one, and what restoring does).

- GET    /api/backup               — a backup, to save (.zip); ?passwords=true with the email password
- POST   /api/backup/inspect       — upload a backup: what's in it (and an id), checked through
- POST   /api/backup/restore       — {"id"}: replace everything with it (409 while a week's being made)
- DELETE /api/backup/inspect/{id}  — not that one after all

Restoring is two steps so the page can say what's in the backup, and
what it replaces, before anything is replaced. One upload waits at a
time, in a temporary folder, until it's restored or another's chosen.

While it's restored, nothing else is changed: WhileRestoring answers
any other change (from any page, or a script) with 409 and why, no week
starts being made (JobStore.paused), and no schedule runs
(Scheduler.paused: a scheduled time waits for the next look).
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from api.job_runner import JobsPaused, JobStore, get_job_store
from api.scheduler import Busy, Scheduler, get_scheduler
from station_studio import backup

router = APIRouter(tags=["backup"])

_waiting: dict[str, Path] = {}  # id -> the uploaded file, in its own temporary folder
_lock = threading.Lock()
RESTORING = threading.Event()
BEING_RESTORED = "Studio is being restored from a backup: try again in a moment."


class WhileRestoring:
    """ASGI middleware: while Studio's database is replaced, a change
    (POST, PUT, PATCH, DELETE) to anything but the backup itself is
    answered 409, rather than made to the database on its way out, or
    in. Reading carries on."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] == "http" and RESTORING.is_set()
                and scope["method"] not in ("GET", "HEAD", "OPTIONS")
                and not scope["path"].startswith("/api/backup")):
            return await JSONResponse({"detail": BEING_RESTORED}, status_code=409)(scope, receive, send)
        return await self.app(scope, receive, send)


def get_database_file() -> Path:
    try:
        return backup.live_database()
    except backup.BackupError as exc:
        raise HTTPException(400, str(exc))


def _forget(upload_id: str | None = None, *, unless_restoring: bool = False) -> None:
    """Remove the waiting upload `upload_id` (all of them when None).
    `unless_restoring`: 409 instead, while one's restored (it may be the
    one being restored), checked under the lock restoring starts under."""
    with _lock:
        if unless_restoring and RESTORING.is_set():
            raise HTTPException(409, BEING_RESTORED)
        ids = list(_waiting) if upload_id is None else [upload_id]
        gone = [_waiting.pop(i) for i in ids if i in _waiting]
    for path in gone:
        shutil.rmtree(path.parent, ignore_errors=True)


@router.get("/api/backup")
def download_backup(passwords: bool = False, database: Path = Depends(get_database_file)) -> FileResponse:
    work = Path(tempfile.mkdtemp(prefix="station-studio-backup-"))
    name = backup.file_name()
    try:
        backup.make(database, work / "backup.zip", password=passwords)
    except backup.BackupError as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise HTTPException(500, str(exc))
    return FileResponse(work / "backup.zip", media_type="application/zip", filename=name,
                        background=BackgroundTask(shutil.rmtree, work, ignore_errors=True))


@router.post("/api/backup/inspect")
def inspect_backup(file: UploadFile = File(...)) -> dict:
    _forget(unless_restoring=True)  # one waits at a time
    work = Path(tempfile.mkdtemp(prefix="station-studio-restore-"))
    upload = work / "upload"
    try:
        with open(upload, "wb") as out:
            shutil.copyfileobj(file.file, out, 1 << 20)
        about = backup.inspect(upload)
    except backup.BackupError as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise HTTPException(400, str(exc))
    except OSError as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise HTTPException(500, f"Couldn't keep the backup to restore: {exc}")
    upload_id = uuid.uuid4().hex
    with _lock:
        _waiting[upload_id] = upload
    return {"id": upload_id, "name": file.filename, **about.to_dict()}


@router.delete("/api/backup/inspect/{upload_id}")
def forget_backup(upload_id: str) -> dict:
    _forget(upload_id, unless_restoring=True)
    return {"ok": True}


class RestoreIn(BaseModel):
    id: str


@router.post("/api/backup/restore")
def restore_backup(payload: RestoreIn, database: Path = Depends(get_database_file),
                   job_store: JobStore = Depends(get_job_store),
                   scheduler: Scheduler = Depends(get_scheduler)) -> dict:
    with _lock:
        upload = _waiting.get(payload.id)
    if upload is None or not upload.is_file():
        raise HTTPException(404, "That backup isn't waiting to be restored any more: choose it again.")
    with _lock:
        if RESTORING.is_set():
            raise HTTPException(409, "Studio is being restored from a backup already.")
        RESTORING.set()
    try:
        with scheduler.paused(), job_store.paused():
            restored = backup.restore(upload, database)
    except (Busy, JobsPaused) as exc:
        raise HTTPException(409, str(exc))
    except backup.BackupError as exc:
        raise HTTPException(400, str(exc))
    finally:
        RESTORING.clear()
    _forget(payload.id)
    return restored.to_dict()
