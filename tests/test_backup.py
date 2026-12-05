"""Backing up Station Studio and restoring it: station_studio/backup.py,
Settings › Backup's routes (api/routers/backup.py), and what keeps weeks
from being made meanwhile (JobStore.paused, the scheduler)."""
from __future__ import annotations

import io
import json
import os
import sqlite3
import time
import zipfile
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.job_runner import KIND_GENERATE, KIND_PREVIEW, JobsPaused, JobStore
from api.scheduler import Busy
from engine import schedule as sched
from engine.seeding import auto_import_starter_pools, seed_all
from station_studio import backup
from station_studio.bootstrap import bundled_path
from tests.test_scheduler import world  # noqa: F401 - the fixture

NOW = datetime(2026, 12, 4, 9, 30)
BEING = "Studio is being restored from a backup: try again in a moment."
EMAIL = {"to": "rob@example.com", "sender": "", "host": "smtp.example.com", "port": 587,
         "security": "starttls", "user": "rob@example.com", "password": "app-pass-1234"}


def _session(path: Path) -> tuple:
    engine = backup._engine(path)
    return engine, Session(engine)


def studio(path: Path, revision: str = "head", *, stations=("starter", "stateful-starter")) -> Path:
    """A Studio database file: migrated (to `revision`), with the bundled
    starter stations and their songs."""
    from alembic import command

    engine = backup._engine(path)
    with engine.begin() as connection:
        config = backup._migrations()
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
    engine.dispose()
    if revision == "head" and stations:
        engine, db = _session(path)
        with db:
            seed_all(db, [bundled_path("stations") / f"{s}.json" for s in stations])
            auto_import_starter_pools(db, bundled_path("stations"))
            db.commit()
        engine.dispose()
    return path


def config(path: Path, key: str, value=None):
    """Read (value None) or set a Config row of the database at `path`."""
    with closing(sqlite3.connect(path)) as con:
        if value is None:
            row = con.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None
        con.execute("INSERT OR REPLACE INTO config(key, value) VALUES (?, ?)",
                    (key, value if isinstance(value, str) else json.dumps(value)))
        con.commit()


def slugs(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as con:
        return sorted(r[0] for r in con.execute("SELECT slug FROM station"))


@pytest.fixture
def here(tmp_path) -> Path:
    """This Studio's database, in its home."""
    (tmp_path / "home").mkdir()
    return studio(tmp_path / "home" / "station_studio.db")


# ---- making one ----------------------------------------------------------------------


def test_a_backup_is_the_database_and_what_it_holds(here, tmp_path):
    config(here, "email", EMAIL)
    config(here, "schedule_lease", {"holder": "x", "until": "2026-12-04T09:31:00"})
    about = backup.make(here, tmp_path / "b.zip", now=NOW)
    assert [s["slug"] for s in about.stations] == ["starter", "stateful-starter"]
    assert about.songs > 0 and about.weeks == 0 and about.email_password
    with zipfile.ZipFile(tmp_path / "b.zip") as zf:
        assert sorted(zf.namelist()) == [backup.MANIFEST, backup.DATABASE]
        manifest = json.loads(zf.read(backup.MANIFEST))
        data = zf.read(backup.DATABASE)
    from station_studio import __version__
    assert manifest == {"format": 1, "app": "Station Studio", "created": "2026-12-04T09:30:00",
                        "version": __version__, "stations": about.stations, "songs": about.songs,
                        "weeks": 0, "email_password": True, "passwords": False}
    # The password isn't in it anywhere, free space included; nor the lease.
    assert b"app-pass-1234" not in data
    copy = tmp_path / "copy.db"
    copy.write_bytes(data)
    assert json.loads(config(copy, "email")) == {**EMAIL, "password": ""}
    assert config(copy, "schedule_lease") is None
    assert not list(tmp_path.glob("*.part"))
    # and here's as it was
    assert json.loads(config(here, "email"))["password"] == "app-pass-1234"


def test_a_backup_has_what_is_still_in_the_write_ahead_log(here, tmp_path):
    """Studio keeps its database in WAL mode: a change not yet written
    into the file is in the backup all the same."""
    con = sqlite3.connect(here)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("UPDATE station SET name = 'Rebirth' WHERE slug = 'starter'")
    con.commit()
    try:
        assert Path(f"{here}-wal").stat().st_size > 0
        about = backup.make(here, tmp_path / "b.zip")
    finally:
        con.close()
    assert {"slug": "starter", "name": "Rebirth"} in about.stations


def test_no_database_no_backup(tmp_path):
    with pytest.raises(backup.BackupError, match="There's no database"):
        backup.make(tmp_path / "none.db", tmp_path / "b.zip")


def test_a_download_is_named_for_when():
    assert backup.file_name(NOW) == "Station Studio backup 2026-12-04 0930.zip"


# ---- reading one ---------------------------------------------------------------------


def _text(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_inspect_says_whats_in_a_backup(here, tmp_path):
    config(here, "email", EMAIL)
    backup.make(here, tmp_path / "b.zip", now=NOW)
    about = backup.inspect(tmp_path / "b.zip")
    assert about.created == "2026-12-04T09:30:00" and about.email_password and not about.older
    assert [s["name"] for s in about.stations][0].startswith("Starter")


def test_a_database_on_its_own_is_a_backup_too(here, tmp_path):
    """The copies Studio keeps before an update (backups/before-update-…db)."""
    about = backup.inspect(here)
    assert about.created is None and about.version is None and len(about.stations) == 2


@pytest.mark.parametrize("make, words", [
    (lambda p: _text(p, "hello"), "That isn't a Station Studio backup"),
    (lambda p: _zip(p, {"photo.jpg": b"x"}), "That .zip isn't a Station Studio backup"),
    (lambda p: _zip(p, {backup.MANIFEST: b"{", backup.DATABASE: b""}), "description can't be read"),
    (lambda p: _zip(p, {backup.MANIFEST: b"[]", backup.DATABASE: b""}), "That .zip isn't a Station Studio backup"),
    (lambda p: _zip(p, {backup.MANIFEST: json.dumps({"format": 2, "version": "2.0.0"}).encode(),
                        backup.DATABASE: b""}), r"made by a newer Station Studio \(2.0.0\)"),
    (lambda p: _zip(p, {backup.MANIFEST: b'{"format": 1}', backup.DATABASE: b"SQLite format 3\x00" + b"\x00" * 200}),
     "database (is damaged|can't be read)"),
    (lambda p: _zip(p, {backup.MANIFEST: b'{"format": 1}', backup.DATABASE: b"not sqlite at all"}),
     "can't be read"),
])
def test_what_isnt_a_backup_says_so(tmp_path, make, words):
    with pytest.raises(backup.BackupError, match=words):
        backup.inspect(make(tmp_path / "upload"))


def test_a_damaged_zip_says_so(here, tmp_path):
    backup.make(here, tmp_path / "b.zip")
    data = bytearray((tmp_path / "b.zip").read_bytes())
    middle = len(data) // 2
    data[middle:middle + 64] = b"\xff" * 64  # inside the compressed database
    (tmp_path / "bad.zip").write_bytes(bytes(data))
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.inspect(tmp_path / "bad.zip")


def test_a_database_that_isnt_studios(tmp_path):
    other = tmp_path / "other.db"
    with closing(sqlite3.connect(other)) as con:
        con.execute("CREATE TABLE notes (id INTEGER)")
    with pytest.raises(backup.BackupError, match="isn't Station Studio's"):
        backup.inspect(other)


def test_a_backup_from_a_newer_studio_is_refused(here, tmp_path):
    with closing(sqlite3.connect(here)) as con:
        con.execute("UPDATE alembic_version SET version_num = 'from_the_future'")
        con.commit()
    with pytest.raises(backup.BackupError, match="made by a newer Station Studio: update Studio"):
        backup.inspect(here)


def test_too_big_isnt_a_backup(here, tmp_path, monkeypatch):
    backup.make(here, tmp_path / "b.zip")
    monkeypatch.setattr(backup, "MAX_DATABASE", 1000)
    with pytest.raises(backup.BackupError, match="too big"):
        backup.inspect(tmp_path / "b.zip")


# ---- restoring -----------------------------------------------------------------------


@pytest.fixture
def theirs(tmp_path) -> Path:
    """A backup of another Studio: only the starter station, renamed."""
    other = studio(tmp_path / "other.db", stations=("starter",))
    with closing(sqlite3.connect(other)) as con:
        con.execute("UPDATE station SET name = 'Their Starter'")
        con.commit()
    backup.make(other, tmp_path / "theirs.zip", now=NOW)
    return tmp_path / "theirs.zip"


def test_restoring_replaces_everything_and_keeps_what_was_here(here, theirs):
    before = slugs(here)
    restored = backup.restore(theirs, here, now=NOW)
    assert slugs(here) == ["starter"] and before == ["starter", "stateful-starter"]
    assert restored.about.stations == [{"slug": "starter", "name": "Their Starter"}]
    saved = Path(restored.saved)
    assert saved == here.parent / "backups" / "before-restore-20261204-093000.zip"
    # What was here is a backup like any other: restoring it undoes the restore.
    assert [s["slug"] for s in backup.inspect(saved).stations] == before
    backup.restore(saved, here, now=NOW)
    assert slugs(here) == before
    assert len(list(saved.parent.glob("before-restore-*.zip"))) == 2  # …-093000 and …-093000-2


def test_only_the_last_few_before_restore_backups_are_kept(here, theirs):
    for minute in range(5):
        backup.restore(theirs, here, now=NOW.replace(minute=minute))
    kept = sorted(p.name for p in (here.parent / "backups").glob("before-restore-*.zip"))
    assert kept == [f"before-restore-20261204-09{m:02d}00.zip" for m in (2, 3, 4)]


def test_restoring_keeps_this_studios_email_password_for_the_same_account(here, theirs, tmp_path):
    other = tmp_path / "other.db"
    config(other, "email", {**EMAIL, "user": "ROB@example.com "})  # the same account, as typed
    backup.make(other, tmp_path / "theirs.zip")
    config(here, "email", EMAIL)
    restored = backup.restore(tmp_path / "theirs.zip", here)
    assert json.loads(config(here, "email"))["password"] == "app-pass-1234"
    assert restored.notes == []


def test_restoring_another_email_account_asks_for_its_password(here, tmp_path):
    other = studio(tmp_path / "other.db", stations=("starter",))
    config(other, "email", {**EMAIL, "user": "someone@else.com"})
    backup.make(other, tmp_path / "theirs.zip")
    config(here, "email", EMAIL)
    restored = backup.restore(tmp_path / "theirs.zip", here)
    assert json.loads(config(here, "email")) == {**EMAIL, "user": "someone@else.com", "password": ""}
    assert restored.notes == ["Enter your email password again in Settings › Email: this backup left it out."]
    assert restored.about.email_password and not restored.about.passwords


def test_restored_schedules_dont_make_up_the_weeks_since(here, tmp_path):
    """A backup's schedule last ran a month before it's restored: its
    times since count as dealt with, rather than run all at once."""
    other = studio(tmp_path / "other.db", stations=("starter",))
    engine, db = _session(other)
    with db:
        sched.save(db, "starter", sched.Schedule(on=True, day=6, time="19:00"), datetime(2026, 11, 1, 12).astimezone())
    engine.dispose()
    backup.make(other, tmp_path / "theirs.zip")
    backup.restore(tmp_path / "theirs.zip", here, now=NOW)
    engine, db = _session(here)
    with db:
        now = NOW.astimezone()  # the scheduler's clock is this computer's, with its zone
        assert sched.due(db, now) == []
        assert sched.handled(db, "starter") == datetime(2026, 11, 29, 19, 0).astimezone()  # the last Sunday 19:00
        assert config(here, "schedule_lease") is None
    engine.dispose()


def test_restoring_says_when_the_exports_folder_isnt_on_this_computer(here, tmp_path):
    other = studio(tmp_path / "other.db", stations=("starter",))
    config(other, "playlist_output_dir", "/Users/someone-else/Music/Station Exports")
    backup.make(other, tmp_path / "theirs.zip")
    restored = backup.restore(tmp_path / "theirs.zip", here)
    assert restored.notes == ["The exports folder from the backup, /Users/someone-else/Music/Station Exports, "
                              "isn't on this computer: choose one in Settings › Exports."]
    config(other, "playlist_output_dir", str(tmp_path))  # one that is
    backup.make(other, tmp_path / "theirs.zip")
    assert backup.restore(tmp_path / "theirs.zip", here).notes == []


def test_a_backup_from_an_older_studio_is_updated_as_its_restored(here, tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory

    scripts = ScriptDirectory.from_config(backup._migrations())
    previous = scripts.get_revision(scripts.get_current_head()).down_revision
    old = studio(tmp_path / "old.db", previous)
    # The running Studio's database is elsewhere: updating the backup's
    # mustn't touch it (migrations/env.py prefers STATION_STUDIO_DB_URL).
    elsewhere = studio(tmp_path / "elsewhere.db", previous)
    monkeypatch.setenv("STATION_STUDIO_DB_URL", f"sqlite:///{elsewhere}")
    about = backup.inspect(old)
    assert about.older and about.stations == []
    backup.restore(old, here)
    head = scripts.get_current_head()
    for path, want in ((here, head), (elsewhere, previous)):
        with closing(sqlite3.connect(path)) as con:
            assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == want


def test_a_backup_with_another_page_size_restores(here, tmp_path):
    other = studio(tmp_path / "other.db", stations=("starter",))
    with closing(sqlite3.connect(other)) as con:
        con.execute("PRAGMA page_size = 8192")
        con.execute("VACUUM")
    con = sqlite3.connect(here)
    con.execute("PRAGMA journal_mode=WAL")  # as Studio has it
    try:
        backup.restore(other, here)
    finally:
        con.close()
    assert slugs(here) == ["starter"]


def test_nothing_changes_when_the_backup_cant_be_restored(here, tmp_path):
    (tmp_path / "junk.zip").write_text("junk")
    with pytest.raises(backup.BackupError):
        backup.restore(tmp_path / "junk.zip", here)
    assert slugs(here) == ["starter", "stateful-starter"]
    assert not (here.parent / "backups").exists()  # nothing saved, as nothing replaced


def test_where_the_backups_go(monkeypatch, tmp_path):
    monkeypatch.setenv("STATION_STUDIO_DB_URL", f"sqlite:///{tmp_path}/x/station_studio.db")
    assert backup.live_database() == tmp_path / "x" / "station_studio.db"
    assert backup.backups_folder() == tmp_path / "x" / "backups"
    monkeypatch.setenv("STATION_STUDIO_DB_URL", "sqlite:///:memory:")
    with pytest.raises(backup.BackupError, match="database file"):
        backup.live_database()


# ---- no weeks made meanwhile ---------------------------------------------------------


def _forever():
    import threading

    stop = threading.Event()

    def factory():
        stop.wait(5)
        return iter(())

    return factory, stop


def test_jobs_that_write_dont_start_while_paused_and_previews_do():
    store = JobStore()
    with store.paused():
        with pytest.raises(JobsPaused, match="being restored"):
            store.start(slug="s", kind=KIND_GENERATE, stream_factory=lambda: iter(()), on_result=lambda r: {})
        assert store.start(slug="s", kind=KIND_PREVIEW, stream_factory=lambda: iter(()), on_result=lambda r: {})
        with pytest.raises(JobsPaused, match="being restored from a backup already"):
            with store.paused():  # one restore at a time
                pass
    store.start(slug="s2", kind=KIND_GENERATE, stream_factory=lambda: iter(()), on_result=lambda r: {})


def test_no_pause_while_a_week_is_being_made():
    store = JobStore()
    factory, stop = _forever()
    store.start(slug="s", kind=KIND_GENERATE, stream_factory=factory, on_result=lambda r: {})
    try:
        with pytest.raises(JobsPaused, match="A week is being made"):
            with store.paused():
                pass
    finally:
        stop.set()


# ---- Settings › Backup ---------------------------------------------------------------


class _Scheduler:
    """The scheduler, as far as a restore goes."""

    def __init__(self):
        self.running = False
        self.was_paused = False

    @contextmanager
    def paused(self):
        from api.scheduler import Busy

        if self.running:
            raise Busy("A scheduled week is being made: try again when it's done.")
        self.was_paused = True
        yield


@pytest.fixture
def page(here):
    from api.job_runner import get_job_store
    from api.main import app
    from api.routers.backup import _forget, get_database_file
    from api.scheduler import get_scheduler

    store, scheduler = JobStore(), _Scheduler()
    app.dependency_overrides[get_database_file] = lambda: here
    app.dependency_overrides[get_job_store] = lambda: store
    app.dependency_overrides[get_scheduler] = lambda: scheduler
    client = TestClient(app, base_url="http://localhost", headers={"X-Station-Studio": "1"})
    client.store, client.scheduler = store, scheduler
    try:
        yield client
    finally:
        app.dependency_overrides.clear()
        _forget()


def _upload(page, data: bytes, name="Station Studio backup.zip"):
    return page.post("/api/backup/inspect", files={"file": (name, io.BytesIO(data), "application/zip")})


def test_settings_downloads_a_backup(page, here):
    r = page.get("/api/backup")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    from station_appkit.window import download_name

    # (encoded, for its spaces: the Mac app's download reads it so)
    assert download_name(r.headers["content-disposition"], "/api/backup").startswith("Station Studio backup 20")
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert json.loads(zf.read(backup.MANIFEST))["stations"][0]["slug"] == "starter"


def test_settings_restores_after_saying_whats_in_it(page, here, theirs):
    r = _upload(page, theirs.read_bytes())
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["name"] == "Station Studio backup.zip" and got["stations"] == [{"slug": "starter", "name": "Their Starter"}]
    assert slugs(here) == ["starter", "stateful-starter"]  # nothing replaced yet
    r = page.post("/api/backup/restore", json={"id": got["id"]})
    assert r.status_code == 200, r.text
    assert slugs(here) == ["starter"] and page.scheduler.was_paused
    assert Path(r.json()["saved"]).parent == here.parent / "backups" and r.json()["notes"] == []
    r = page.post("/api/backup/restore", json={"id": got["id"]})  # it's gone once restored
    assert r.status_code == 404 and "choose it again" in r.json()["detail"]


def test_settings_says_what_isnt_a_backup(page):
    r = _upload(page, b"hello", name="notes.txt")
    assert r.status_code == 400 and r.json()["detail"].startswith("That isn't a Station Studio backup")


def test_one_backup_waits_at_a_time_and_can_be_let_go(page, theirs):
    first = _upload(page, theirs.read_bytes()).json()["id"]
    second = _upload(page, theirs.read_bytes()).json()["id"]
    assert page.post("/api/backup/restore", json={"id": first}).status_code == 404
    assert page.delete(f"/api/backup/inspect/{second}").json() == {"ok": True}
    assert page.post("/api/backup/restore", json={"id": second}).status_code == 404


def test_settings_wont_restore_while_a_week_is_being_made(page, here, theirs):
    upload = _upload(page, theirs.read_bytes()).json()["id"]
    page.scheduler.running = True
    r = page.post("/api/backup/restore", json={"id": upload})
    assert r.status_code == 409 and "scheduled week is being made" in r.json()["detail"]
    page.scheduler.running = False
    factory, stop = _forever()
    page.store.start(slug="starter", kind=KIND_GENERATE, stream_factory=factory, on_result=lambda r: {})
    try:
        r = page.post("/api/backup/restore", json={"id": upload})
        assert r.status_code == 409 and r.json()["detail"] == "A week is being made: try again when it's done."
    finally:
        stop.set()
    assert slugs(here) == ["starter", "stateful-starter"]


def test_nothing_else_changes_while_studio_is_restored(page, here):
    """Making a week (either way), editing, anything: 409, saying why,
    until the restore's done. Reading carries on."""
    from api.routers.backup import RESTORING

    RESTORING.set()
    try:
        for path in ("/api/stations/starter/generate", "/api/stations/starter/jobs/generate", "/api/phone"):
            r = page.post(path, json={"week": 1, "seed": 7})
            assert r.status_code == 409, path
            assert r.json()["detail"] == "Studio is being restored from a backup: try again in a moment."
        assert page.put("/api/phone", json={"ntfy": ""}).status_code == 409
        assert page.get("/api/backup").status_code == 200  # reading
        r = page.post("/api/backup/restore", json={"id": "x"})  # the backup's own: says why itself
        assert r.status_code == 404
    finally:
        RESTORING.clear()


def test_the_backup_waiting_stays_put_while_its_restored(page, theirs):
    """Choosing another, or Cancel, from another window mid-restore would
    take away the one being restored."""
    from api.routers.backup import RESTORING

    upload = _upload(page, theirs.read_bytes()).json()["id"]
    RESTORING.set()
    try:
        for r in (_upload(page, theirs.read_bytes()), page.delete(f"/api/backup/inspect/{upload}")):
            assert r.status_code == 409 and r.json()["detail"] == BEING
    finally:
        RESTORING.clear()
    assert page.post("/api/backup/restore", json={"id": upload}).status_code == 200


def test_one_restore_at_a_time(page, theirs):
    from api.routers.backup import RESTORING

    upload = _upload(page, theirs.read_bytes()).json()["id"]
    RESTORING.set()
    try:
        r = page.post("/api/backup/restore", json={"id": upload})
        assert r.status_code == 409 and r.json()["detail"] == "Studio is being restored from a backup already."
    finally:
        RESTORING.clear()


def test_a_scheduled_week_waits_while_studio_is_restored(world):  # noqa: F811
    """The scheduler's own runs don't come through the page. Paused, it
    doesn't look (nor take the schedules' lease, a write); a scheduled
    time, even for a week that's there already (no week to make, so no
    job), waits for the next look; Run it now doesn't start."""
    Session, scheduler, clock, tmp = world
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=clock().weekday(), time="00:00"), clock() - timedelta(days=1))
    with scheduler.paused():
        assert scheduler.run_due() == []
        assert scheduler.run("ts", due=clock()) == {}  # nothing recorded: the next look runs it
        assert scheduler.run_now("ts") is False
        with pytest.raises(Busy):
            with scheduler.paused():  # one restore at a time
                pass
    with Session() as db:
        assert sched.runs(db, "ts") == [] and config_value(db, sched.LEASE_KEY) is None
    assert [r["status"] for r in scheduler.run_due()] == ["ok"]  # and after, it runs


def test_no_pause_while_a_scheduled_week_is_under_way(world):  # noqa: F811
    Session, scheduler, clock, tmp = world
    scheduler._running["ts"] = "Generating week 3"
    with pytest.raises(Busy, match="A scheduled week is being made"):
        with scheduler.paused():
            pass


def test_making_a_week_by_hand_says_why_it_waits(world):  # noqa: F811
    """A Run it now already under way when the restore starts reaches
    making the week: refused, it says why."""
    Session, scheduler, clock, tmp = world
    with scheduler.job_store.paused():
        by_hand = scheduler.run("ts")
    assert by_hand["status"] == "failed" and by_hand["message"] == BEING


def config_value(db, key):
    from engine.models import Config

    row = db.query(Config).filter(Config.key == key).first()
    return row.value if row else None


def test_settings_says_when_theres_nothing_to_back_up(page, here, monkeypatch):
    from api.main import app
    from api.routers.backup import get_database_file

    here.unlink()
    r = page.get("/api/backup")
    assert r.status_code == 500 and r.json()["detail"].startswith("There's no database at")
    app.dependency_overrides.pop(get_database_file)
    monkeypatch.setenv("STATION_STUDIO_DB_URL", "sqlite:///:memory:")
    r = page.get("/api/backup")
    assert r.status_code == 400 and "database file" in r.json()["detail"]


def test_any_folder_name_will_do(tmp_path):
    """Opened read-only as a file: URI, a path with a space, # or ? (or
    Windows' backslashes) still names the right file."""
    odd = tmp_path / "Station Studio #1 ?"
    odd.mkdir()
    db = studio(odd / "station_studio.db", stations=("starter",))
    backup.make(db, odd / "b.zip")
    assert [s["slug"] for s in backup.inspect(odd / "b.zip").stations] == ["starter"]
    assert backup.restore(odd / "b.zip", db).about.stations[0]["slug"] == "starter"


def test_nothing_restored_when_whats_here_cant_be_saved_first(here, theirs, monkeypatch):
    def full(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup, "_make", full)
    with pytest.raises(backup.BackupError, match="Couldn't save what's here first, so nothing was restored. "
                                                 "Couldn't write the backup to .*No space left on device"):
        backup.restore(theirs, here)
    assert slugs(here) == ["starter", "stateful-starter"]


def test_undoing_a_restore_brings_the_email_password_back(here, tmp_path):
    """What was here is saved with its password (it stays beside the
    database, which has it anyway), so undoing is exact even after a
    backup of another account."""
    other = studio(tmp_path / "other.db", stations=("starter",))
    config(other, "email", {**EMAIL, "user": "someone@else.com"})
    backup.make(other, tmp_path / "theirs.zip")
    config(here, "email", EMAIL)
    restored = backup.restore(tmp_path / "theirs.zip", here)
    assert json.loads(config(here, "email"))["password"] == ""
    assert not backup.inspect(Path(restored.saved)).email_password  # kept, not left out
    backup.restore(Path(restored.saved), here)
    assert json.loads(config(here, "email")) == EMAIL


def test_a_database_from_before_migrations_is_too_old(tmp_path):
    old = studio(tmp_path / "old.db")
    with closing(sqlite3.connect(old)) as con:
        con.execute("DROP TABLE alembic_version")
    with pytest.raises(backup.BackupError, match="from a Station Studio too old to restore here"):
        backup.inspect(old)


def test_a_backup_from_the_first_studio_takes_every_update(here, tmp_path):
    from alembic.script import ScriptDirectory

    scripts = ScriptDirectory.from_config(backup._migrations())
    first = list(scripts.walk_revisions())[-1].revision
    old = studio(tmp_path / "first.db", first)
    backup.restore(old, here)
    with closing(sqlite3.connect(here)) as con:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == scripts.get_current_head()
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_an_older_backups_weeks_come_through_its_updates(here, tmp_path):
    """Updates that move data (each week's first version, from its
    playlist) run on a backup's weeks, in the one transaction restoring
    runs them in."""
    from alembic import command
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from api.deps import get_db
    from api.main import app

    old = studio(tmp_path / "old.db", stations=("starter",))
    engine = backup._engine(old)
    made = sessionmaker(engine)

    def db():
        with made() as s:
            yield s

    app.dependency_overrides[get_db] = db
    try:
        client = TestClient(app, base_url="http://localhost")
        for week in (1, 2):
            assert client.post("/api/stations/starter/generate", json={"week": week, "seed": 5}).status_code == 201
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
    with closing(sqlite3.connect(old)) as con:
        entries = con.execute("SELECT COUNT(*) FROM playlist_entry").fetchone()[0]
    engine = backup._engine(old)
    with engine.begin() as connection:  # back to before playlist versions
        config_ = backup._migrations()
        config_.attributes["connection"] = connection
        command.downgrade(config_, "08c84df31980")
    engine.dispose()
    about = backup.inspect(old)
    assert about.older and about.weeks == 2
    backup.restore(old, here)
    with closing(sqlite3.connect(here)) as con:
        assert con.execute("SELECT COUNT(*) FROM playlist").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM playlist_version").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM playlist_entry").fetchone()[0] == entries
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_whats_left_of_a_restore_cut_short_is_tidied(here, theirs):
    left = here.parent / ".restore-abc123"
    left.mkdir()
    (left / "station_studio.db").write_bytes(b"x" * 1000)
    recent = here.parent / ".restore-now"
    recent.mkdir()
    old = time.time() - 2 * 3600
    os.utime(left, (old, old))
    backup.restore(theirs, here)
    assert not left.exists()
    assert recent.exists()  # maybe another's under way: not yet


def test_a_running_studio_is_seen(here):
    assert not backup.in_use(here)
    later = datetime.now().astimezone() + timedelta(seconds=60)
    config(here, "schedule_lease", {"by": "x", "until": later.isoformat()})
    assert backup.in_use(here)
    config(here, "schedule_lease", {"by": "x", "until": (later - timedelta(minutes=5)).isoformat()})
    assert not backup.in_use(here)  # quit (or crashed) a while ago
    config(here, "schedule_lease", "not json")
    assert not backup.in_use(here)
    assert not backup.in_use(here.parent / "none.db")


def test_the_studio_running_the_schedules_still_does_after_a_restore(here, tmp_path):
    """The lease is this database's, not the backup's: the Studio that's
    restoring holds it on, so it's still seen running (and another
    Studio on the database doesn't take the schedules over)."""
    other = studio(tmp_path / "other.db", stations=("starter",))
    config(other, "schedule_lease", {"by": "the old computer's", "until": "2099-01-01T00:00:00+00:00"})
    backup.make(other, tmp_path / "theirs.zip")  # (left out of the backup anyway)
    ours = {"by": "this Studio", "until": "2026-12-04T09:31:30+00:00"}
    config(here, "schedule_lease", ours)
    backup.restore(tmp_path / "theirs.zip", here)
    assert json.loads(config(here, "schedule_lease")) == ours
    config(other, "schedule_lease", {"by": "the old computer's", "until": "2099-01-01T00:00:00+00:00"})
    backup.restore(other, here)  # a database copy, with a lease in it: ours still
    assert json.loads(config(here, "schedule_lease")) == ours


def test_include_passwords_puts_the_email_password_in(here, tmp_path):
    """Asked for (Include passwords), the password's in the backup, and
    restoring it on another computer needs nothing entered again."""
    config(here, "email", EMAIL)
    about = backup.make(here, tmp_path / "b.zip", password=True)
    assert about.passwords and not about.email_password
    with zipfile.ZipFile(tmp_path / "b.zip") as zf:
        assert b"app-pass-1234" in zf.read(backup.DATABASE)
        assert json.loads(zf.read(backup.MANIFEST))["passwords"] is True
    assert backup.inspect(tmp_path / "b.zip").passwords
    elsewhere = studio(tmp_path / "elsewhere.db", stations=("starter",))  # no email account set up there
    restored = backup.restore(tmp_path / "b.zip", elsewhere)
    assert json.loads(config(elsewhere, "email")) == EMAIL and restored.notes == []
    assert restored.about.passwords and not restored.about.email_password  # as inspect said
    # without one to include, it says so
    assert not backup.make(studio(tmp_path / "plain.db"), tmp_path / "p.zip", password=True).passwords


def test_settings_downloads_a_backup_with_passwords_when_asked(page, here):
    config(here, "email", EMAIL)
    plain = page.get("/api/backup")
    with zipfile.ZipFile(io.BytesIO(plain.content)) as zf:
        assert b"app-pass-1234" not in zf.read(backup.DATABASE)
    asked = page.get("/api/backup", params={"passwords": "true"})
    with zipfile.ZipFile(io.BytesIO(asked.content)) as zf:
        assert b"app-pass-1234" in zf.read(backup.DATABASE)
    r = _upload(page, asked.content)
    assert r.json()["passwords"] is True and r.json()["email_password"] is False
