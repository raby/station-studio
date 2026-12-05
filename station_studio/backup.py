"""Backing up Station Studio, and restoring it from a backup: Settings ›
Backup (api/routers/backup.py) and `station-studio backup` / `restore`.

A backup is one .zip: Studio's database, and station-studio-backup.json
saying what's in it. The database holds everything Studio has: its
stations, their songs and weeks, schedules and settings. (The stations
folder's files are templates for a Studio with no stations yet, so they
aren't needed.) The copy is SQLite's own backup, so it's whole even
while Studio is busy.

Left out of a backup:
  * The email password (Settings › Email), unless asked for (Include
    passwords, `--passwords`): a backup is a file that can end up
    anywhere, and anyone with one that has it can read it. Restoring
    one without it keeps this Studio's password when the backup's email
    is for the same account; otherwise it's entered again. (The backup
    saved before a restore keeps it: it stays in backups/, beside the
    database that has it anyway, so undoing a restore brings it back too.)
  * Which Studio is running the schedules (engine.schedule's lease).

Restoring replaces everything in Studio with the backup's, after saving
what's here as a backup (backups/before-restore-…zip, the last few
kept), so a restore can be undone by restoring that. A backup from an
older Studio is updated first, as Studio updates its own database; one
from a newer Studio is refused. Scheduled weeks don't make up the weeks
a backup's schedules missed since it was made. A database file on its
own (the copies Studio keeps before an update, backups/before-update-…db)
restores the same way.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

MANIFEST = "station-studio-backup.json"
DATABASE = "station_studio.db"
FORMAT = 1
# Bigger than any real Studio by far: a file claiming more isn't one.
MAX_DATABASE = 8 * 1024**3
KEPT = 3  # before-restore backups kept
_SQLITE = b"SQLite format 3\x00"
_BEFORE_RESTORE = re.compile(r"before-restore-(\d{8}-\d{6})(?:-(\d+))?\.zip")


class BackupError(Exception):
    """What's wrong with a backup, or with making or restoring one, in
    words for the page."""


@dataclass
class About:
    """What a backup holds, for the page to ask before restoring."""

    created: str | None  # ISO, local time; None for a bare database copy
    version: str | None  # the Studio that made it
    stations: list[dict] = field(default_factory=list)  # [{"slug", "name"}]
    songs: int = 0
    weeks: int = 0
    email_password: bool = False  # left out of it (the account had one)
    passwords: bool = False  # the email password's in it (Include passwords)
    older: bool = False  # made by an older Studio: updated as it's restored

    def to_dict(self) -> dict:
        return asdict(self)


# ---- where ---------------------------------------------------------------------------


def live_database() -> Path:
    """The running Studio's database file; BackupError if it isn't a
    file this can copy (a database server, or one in memory)."""
    from station_studio.bootstrap import _db_path_from_url
    from station_studio.home import db_url

    path = _db_path_from_url(os.environ.get("STATION_STUDIO_DB_URL") or db_url())
    if path is None:
        raise BackupError("Only a Studio keeping its stations in a database file can be backed up here.")
    return path


def in_use(database: Path, now: _dt.datetime | None = None) -> bool:
    """Whether a Station Studio is running on `database` now: one is
    holding its schedules (engine.schedule's lease, renewed every half
    minute while it runs). `station-studio restore` waits for it to quit:
    restoring in its Settings › Backup keeps it from changing anything
    meanwhile, which a restore from outside can't."""
    if not database.is_file():
        return False
    try:
        con = _read_only(database)
        try:
            row = con.execute("SELECT value FROM config WHERE key = 'schedule_lease'").fetchone()
        finally:
            con.close()
        until = _dt.datetime.fromisoformat(json.loads(row[0])["until"]) if row and row[0] else None
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        return False
    return until is not None and until > (now or _dt.datetime.now()).astimezone()


def backups_folder(database: Path | None = None) -> Path:
    """backups/ beside the database, where the copies before an update
    and before a restore go, and `station-studio backup` writes."""
    return (database or live_database()).parent / "backups"


def file_name(now: _dt.datetime | None = None) -> str:
    """A download's name: Station Studio backup 2026-12-04 0930.zip."""
    return f"Station Studio backup {(now or _dt.datetime.now()).strftime('%Y-%m-%d %H%M')}.zip"


def _engine(database: Path):
    """SQLAlchemy's, for `database` alone: its URL made from the path, not
    written out, so a # or ? in it isn't taken for part of the address."""
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL
    from sqlalchemy.pool import NullPool

    return create_engine(URL.create("sqlite", database=str(database)), poolclass=NullPool)


def _read_only(database: Path) -> sqlite3.Connection:
    """A connection that can't change `database`: as a file: URI, which
    takes any path (Windows', or one with a space, # or ?) as_uri spells."""
    return sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)


def _work(folder: Path | None, prefix: str):
    """A temporary folder (in `folder`, else the system's). Not being able
    to remove it afterwards (Windows can hold a file a moment longer)
    doesn't undo what was done in it: _tidy has it next time."""
    return tempfile.TemporaryDirectory(dir=folder, prefix=prefix, ignore_cleanup_errors=True)


def _tidy(folder: Path, prefix: str, older_than: _dt.timedelta = _dt.timedelta(hours=1)) -> None:
    """Work folders a backup or restore left behind in `folder` (Studio
    quit, or crashed, part way through): each the size of the database."""
    cutoff = _dt.datetime.now().timestamp() - older_than.total_seconds()
    try:
        left = [p for p in folder.iterdir() if p.is_dir() and p.name.startswith(prefix)]
    except OSError:
        return
    for path in left:
        try:
            if path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


# ---- making one ----------------------------------------------------------------------


def make(database: Path, out: Path, *, now: _dt.datetime | None = None, password: bool = False) -> About:
    """Write a backup of `database` to `out` (a .zip), written under a
    temporary name and moved into place. Returns what's in it. The email
    password is left out unless `password` (Include passwords, and
    save_before_restore's)."""
    from station_studio import __version__

    now = now or _dt.datetime.now()
    if not database.is_file():
        raise BackupError(f"There's no database at {database} to back up.")
    try:
        return _make(database, out, now, __version__, password)
    except OSError as exc:  # no room, or a folder that can't be written to
        raise BackupError(f"Couldn't write the backup to {out}: {exc}") from exc


def _make(database: Path, out: Path, now: _dt.datetime, version: str, password: bool) -> About:
    out.parent.mkdir(parents=True, exist_ok=True)
    _tidy(out.parent, ".backup-")
    with _work(out.parent, ".backup-") as work:
        copy = Path(work) / DATABASE
        try:
            _copy_database(database, copy)
            had_password = _leave_out(copy, password)
            kept_password = password and _has_password(copy)
            about = _about(copy)
        except sqlite3.Error as exc:
            raise BackupError(f"Couldn't copy Studio's database: {exc}") from exc
        about.created = now.isoformat(timespec="seconds")
        about.version = version
        about.email_password = had_password
        about.passwords = kept_password
        manifest = {"format": FORMAT, "app": "Station Studio", **about.to_dict()}
        manifest.pop("older")
        part = out.with_name(out.name + ".part")
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
                zf.write(copy, DATABASE)
            os.replace(part, out)
        finally:
            part.unlink(missing_ok=True)  # (gone already once it's moved into place)
    return about


def _copy_database(src_file: Path, dest_file: Path) -> None:
    """SQLite's own copy: whole, with what's still in the write-ahead
    log, even while Studio's writing."""
    src = sqlite3.connect(src_file)
    try:
        dest = sqlite3.connect(dest_file)
        try:
            src.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")  # one file, no -wal beside it
        finally:
            dest.close()
    finally:
        src.close()


def _leave_out(copy: Path, password: bool = False) -> bool:
    """Take the email password (unless `password`) and the schedules'
    lease out of a copy, and squeeze it so they're not left in its free
    space either. True when a password was left out."""
    con = sqlite3.connect(copy)
    try:
        had = False
        row = con.execute("SELECT value FROM config WHERE key = 'email'").fetchone()
        if row and row[0]:
            try:
                email = json.loads(row[0])
            except ValueError:
                email = None
            if isinstance(email, dict) and email.get("password") and not password:
                had = True
                email["password"] = ""
                con.execute("UPDATE config SET value = ? WHERE key = 'email'", (json.dumps(email),))
        con.execute("DELETE FROM config WHERE key = 'schedule_lease'")
        con.commit()
        con.execute("VACUUM")
        return had
    finally:
        con.close()


def _has_password(database: Path) -> bool:
    email = _email(database)
    return isinstance(email, dict) and bool(email.get("password"))


def _about(database: Path) -> About:
    con = _read_only(database)
    try:
        stations = [{"slug": s, "name": n} for s, n in
                    con.execute("SELECT slug, name FROM station ORDER BY name COLLATE NOCASE")]
        songs = con.execute("SELECT COUNT(*) FROM track").fetchone()[0]
        weeks = con.execute("SELECT COUNT(*) FROM playlist").fetchone()[0]
    finally:
        con.close()
    return About(created=None, version=None, stations=stations, songs=songs, weeks=weeks)


# ---- reading one ---------------------------------------------------------------------


def unpack(upload: Path, work: Path) -> tuple[Path, dict]:
    """The database in `upload` (a backup .zip, or a database file on
    its own), as a file in `work`, and the backup's manifest ({} for a
    database on its own). BackupError when it isn't one."""
    with open(upload, "rb") as f:
        head = f.read(len(_SQLITE))
    database = work / DATABASE
    if head == _SQLITE:
        shutil.copyfile(upload, database)
        return database, {}
    if not zipfile.is_zipfile(upload):
        raise BackupError("That isn't a Station Studio backup: choose the .zip a backup was saved as.")
    try:
        with zipfile.ZipFile(upload) as zf:
            names = set(zf.namelist())
            if MANIFEST not in names or DATABASE not in names:
                raise BackupError("That .zip isn't a Station Studio backup.")
            try:
                manifest = json.loads(zf.read(MANIFEST))
            except ValueError as exc:
                raise BackupError("That backup's description can't be read: it may be damaged.") from exc
            if not isinstance(manifest, dict) or not isinstance(manifest.get("format"), int):
                raise BackupError("That .zip isn't a Station Studio backup.")
            if manifest["format"] > FORMAT:
                raise BackupError(f"That backup was made by a newer Station Studio ({manifest.get('version')}): "
                                  "update Studio, then restore it.")
            if zf.getinfo(DATABASE).file_size > MAX_DATABASE:
                raise BackupError("That backup is too big to be a Station Studio backup.")
            written = 0
            with zf.open(DATABASE) as src, open(database, "wb") as dest:
                while chunk := src.read(1 << 20):
                    written += len(chunk)
                    if written > MAX_DATABASE:
                        raise BackupError("That backup is too big to be a Station Studio backup.")
                    dest.write(chunk)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error) as exc:
        database.unlink(missing_ok=True)
        raise BackupError("That backup is damaged: it can't be read.") from exc
    except OSError as exc:  # the disk's: no room for it, say
        database.unlink(missing_ok=True)
        raise BackupError(f"Couldn't read the backup: {exc}") from exc
    return database, manifest


def inspect(upload: Path) -> About:
    """What's in a backup (or a database file on its own), checked
    through: BackupError saying why it can't be restored, if it can't."""
    with _work(None, "station-studio-restore-") as work:
        database, manifest = unpack(upload, Path(work))
        about = _check(database)
        about.passwords = _has_password(database)  # (a database on its own may have it too)
    about.created = manifest.get("created") if isinstance(manifest.get("created"), str) else None
    about.version = manifest.get("version") if isinstance(manifest.get("version"), str) else None
    about.email_password = bool(manifest.get("email_password"))
    return about


def _check(database: Path) -> About:
    """That `database` is a whole Station Studio database this Studio
    can take: what's in it."""
    try:
        con = _read_only(database)
        try:
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BackupError("That backup's database is damaged.")
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not {"station", "track", "playlist", "config"} <= tables:
                raise BackupError("That database isn't Station Studio's.")
            row = con.execute("SELECT version_num FROM alembic_version").fetchone() \
                if "alembic_version" in tables else None
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"That backup's database can't be read: {exc}") from exc
    revision, head, known = row[0] if row else None, *_revisions()
    if revision is None:
        raise BackupError("That database is from a Station Studio too old to restore here.")
    if revision not in known:
        raise BackupError("That backup was made by a newer Station Studio: update Studio, then restore it.")
    try:
        about = _about(database)
    except sqlite3.Error as exc:
        raise BackupError(f"That backup's database can't be read: {exc}") from exc
    about.older = revision != head
    return about


def _migrations():
    from alembic.config import Config

    from station_studio.bootstrap import bundled_path

    config = Config()
    config.set_main_option("script_location", str(bundled_path("migrations")))
    return config


def _revisions() -> tuple[str, set[str]]:
    from alembic.script import ScriptDirectory

    scripts = ScriptDirectory.from_config(_migrations())
    return scripts.get_current_head(), {s.revision for s in scripts.walk_revisions()}


def _update(database: Path) -> None:
    """Bring a backup's database up to this Studio's, as Studio does its
    own when it's updated (migrations/), on that file alone."""
    from alembic import command

    engine = _engine(database)
    try:
        with engine.begin() as connection:
            config = _migrations()
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    finally:
        engine.dispose()


# ---- restoring -----------------------------------------------------------------------


@dataclass
class Restored:
    about: About
    saved: str  # the backup of what was here before
    notes: list[str] = field(default_factory=list)  # anything to do now, in words

    def to_dict(self) -> dict:
        return {"about": self.about.to_dict(), "saved": self.saved, "notes": self.notes}


def restore(upload: Path, database: Path, *, now: _dt.datetime | None = None) -> Restored:
    """Replace everything in the Studio whose database is `database`
    with the backup `upload`'s, after saving what's there as a backup in
    backups/. The database file stays where it is (SQLite copies the
    backup into it), so Studio needn't stop."""
    now = now or _dt.datetime.now()
    _tidy(database.parent, ".restore-")
    with _work(database.parent, ".restore-") as work:
        incoming, manifest = unpack(upload, Path(work))
        about = _check(incoming)
        about.created = manifest.get("created") if isinstance(manifest.get("created"), str) else None
        about.version = manifest.get("version") if isinstance(manifest.get("version"), str) else None
        about.email_password = bool(manifest.get("email_password"))
        about.passwords = _has_password(incoming)  # as inspect says it
        try:
            if about.older:
                _update(incoming)
            notes = _ready(incoming, database, now)
            _match_page_size(incoming, database)
        except sqlite3.Error as exc:
            raise BackupError(f"Couldn't get the backup ready: {exc}") from exc
        except Exception as exc:  # a migration's, say: nothing's been changed yet
            if isinstance(exc, BackupError):
                raise
            raise BackupError(f"Couldn't update the backup to this Station Studio: {exc}") from exc
        try:
            saved = save_before_restore(database, now)
        except (BackupError, OSError) as exc:
            raise BackupError(f"Couldn't save what's here first, so nothing was restored. {exc}") from exc
        try:
            src = sqlite3.connect(incoming)
            try:
                dest = sqlite3.connect(database, timeout=30)
                try:
                    src.backup(dest)
                finally:
                    dest.close()
            finally:
                src.close()
        except sqlite3.Error as exc:
            raise BackupError(f"Couldn't restore it ({exc}). Nothing was changed: what was here is also "
                              f"saved in {saved}.") from exc
    notes += _elsewhere(database)
    return Restored(about=about, saved=str(saved), notes=notes)


def _ready(incoming: Path, database: Path, now: _dt.datetime) -> list[str]:
    """The backup's database made right for here: this Studio's email
    password kept when it's the same account, which Studio runs the
    schedules kept as it is here (the one restoring, still), and its
    schedules not making up for the time since. What to tell the person."""
    from sqlalchemy.orm import Session

    from engine import schedule

    notes = []
    theirs = _email(incoming)
    ours = _email(database) if database.is_file() else None
    if isinstance(theirs, dict) and theirs.get("host") and not theirs.get("password"):
        same = isinstance(ours, dict) and ours.get("password") and all(
            str(ours.get(k) or "").strip().lower() == str(theirs.get(k) or "").strip().lower()
            for k in ("host", "user"))
        if same:
            theirs["password"] = ours["password"]
        elif theirs.get("user"):
            notes.append("Enter your email password again in Settings › Email: this backup left it out.")
    lease = _config(database, "schedule_lease") if database.is_file() else None
    con = sqlite3.connect(incoming)
    try:
        if isinstance(theirs, dict):
            con.execute("UPDATE config SET value = ? WHERE key = 'email'", (json.dumps(theirs),))
        con.execute("DELETE FROM config WHERE key = 'schedule_lease'")
        if lease is not None:
            con.execute("INSERT INTO config(key, value) VALUES ('schedule_lease', ?)", (lease,))
        con.commit()
    finally:
        con.close()
    engine = _engine(incoming)
    try:
        with Session(engine) as db:
            # in this computer's time, with its zone, as the scheduler's clock
            schedule.settle(db, now.astimezone())
    finally:
        engine.dispose()
    return notes


def _config(database: Path, key: str) -> str | None:
    con = _read_only(database)
    try:
        row = con.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return row[0] if row else None


def _email(database: Path):
    value = _config(database, "email")
    try:
        return json.loads(value) if value else None
    except ValueError:
        return None


def _match_page_size(incoming: Path, database: Path) -> None:
    """SQLite copies into a database in write-ahead-log mode only from
    one with the same page size."""
    if not database.is_file():
        return
    con = _read_only(database)
    try:
        size = con.execute("PRAGMA page_size").fetchone()[0]
    finally:
        con.close()
    con = sqlite3.connect(incoming)
    try:
        if con.execute("PRAGMA page_size").fetchone()[0] != size:
            con.execute(f"PRAGMA page_size = {int(size)}")
            con.execute("VACUUM")
    finally:
        con.close()


def _elsewhere(database: Path) -> list[str]:
    """The exports folder, when the restored setting names one that
    isn't on this computer (a backup from another one)."""
    con = _read_only(database)
    try:
        row = con.execute("SELECT value FROM config WHERE key = 'playlist_output_dir'").fetchone()
    finally:
        con.close()
    folder = (row[0] or "").strip() if row else ""
    if folder and Path(folder).expanduser().is_absolute() and not Path(folder).expanduser().is_dir():
        return [f"The exports folder from the backup, {folder}, isn't on this computer: "
                "choose one in Settings › Exports."]
    return []


def save_before_restore(database: Path, now: _dt.datetime) -> Path:
    """What's here, as a backup in backups/, before it's replaced: the
    last few kept."""
    folder = backups_folder(database)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    out = folder / f"before-restore-{stamp}.zip"
    n = 1
    while out.exists():
        n += 1
        out = folder / f"before-restore-{stamp}-{n}.zip"
    if database.is_file():
        make(database, out, now=now, password=True)
    kept = sorted((m.group(1), int(m.group(2) or 1), f)
                  for f in folder.iterdir() if (m := _BEFORE_RESTORE.fullmatch(f.name)))
    for *_, old in kept[:-KEPT]:
        old.unlink(missing_ok=True)
    return out
