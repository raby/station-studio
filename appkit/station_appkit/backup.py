"""A backup of an app's settings, and restoring from one: Station Player's
and Station Server's (Settings › Backup). Station Studio's is its
database instead (station_studio/backup.py), but looks the same to the
person: one .zip, said what's in it before anything's replaced, and what
was there kept first, so a restore can be undone.

A backup is a .zip of named files (config.json, logos/…, each app
choosing which) and backup.json: which app made it, its version, when,
and a few words on what's in it for the page. The app decides what's
secret and leaves it out unless asked (Include passwords).

    pack(out, app="Station Player", version="0.31.0", files={"config.json": data}, about={...})
    contents = unpack(upload, app="Station Player", allowed=lambda name: ...)
    saved = save_before(home / "backups", lambda path: pack(path, ...))
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import threading
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

MANIFEST = "backup.json"
MANIFEST_MAX = 1024**2  # a few lines: one bigger isn't one
FORMAT = 1
KEPT = 3  # backups kept from before restores
_BEFORE = re.compile(r"before-restore-(\d{8}-\d{6})(?:-(\d+))?\.zip")
_APPS = ("Station Studio", "Station Player", "Station Server")


class BackupError(Exception):
    """What's wrong with a backup, or with making or restoring one, in
    words for the page."""


@dataclass
class Contents:
    """A backup, read: its manifest, and its files by name."""

    manifest: dict
    files: dict[str, bytes] = field(default_factory=dict)

    @property
    def about(self) -> dict:
        about = self.manifest.get("about")
        return about if isinstance(about, dict) else {}

    def json(self, name: str):
        """A file of it, as JSON: BackupError if it isn't."""
        try:
            return json.loads(self.files[name])
        except (KeyError, ValueError, UnicodeDecodeError) as exc:
            raise BackupError(f"That backup's {name} can't be read: it may be damaged.") from exc


def file_name(app: str, now: _dt.datetime | None = None) -> str:
    """A download's name: Station Player backup 2026-12-04 0930.zip."""
    return f"{app} backup {(now or _dt.datetime.now()).strftime('%Y-%m-%d %H%M')}.zip"


def folder_files(folder: Path, prefix: str, keep: Callable[[Path], bool] = lambda p: True) -> dict[str, bytes]:
    """The files in `folder` (not its folders), named prefix/name."""
    try:
        paths = sorted(p for p in folder.iterdir() if p.is_file() and keep(p))
    except OSError:
        return {}
    files = {}
    for path in paths:
        try:
            files[f"{prefix}/{path.name}"] = path.read_bytes()
        except OSError:
            pass  # gone meanwhile
    return files


def pack(out: Path, *, app: str, version: str, files: dict[str, bytes], about: dict | None = None,
         now: _dt.datetime | None = None) -> None:
    """Write a backup to `out`, under a temporary name moved into place."""
    manifest = {"format": FORMAT, "app": app, "version": version,
                "created": (now or _dt.datetime.now()).isoformat(timespec="seconds"), "about": about or {}}
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(out.name + ".part")
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
                for name, data in sorted(files.items()):
                    zf.writestr(_safe(name), data)
            os.replace(part, out)
        finally:
            part.unlink(missing_ok=True)
    except OSError as exc:
        raise BackupError(f"Couldn't write the backup to {out}: {exc}") from exc


def to_bytes(**kwargs) -> bytes:
    """pack(), into memory: for a download."""
    with tempfile.TemporaryDirectory(prefix="station-backup-", ignore_cleanup_errors=True) as work:
        out = Path(work) / "backup.zip"
        pack(out, **kwargs)
        return out.read_bytes()


def _safe(name: str) -> str:
    """A member name that stays where it's put: relative, no .., / only."""
    path = PurePosixPath(name)
    if not name or "\\" in name or path.is_absolute() or ".." in path.parts or name.startswith("/") \
            or any(part in ("", ".") for part in name.split("/")):
        raise BackupError(f"That backup has a file it shouldn't: {name}")
    return name


def unpack(upload: Path, *, app: str, allowed: Callable[[str], bool], max_bytes: int = 512 * 1024**2) -> Contents:
    """Read a backup of `app` from `upload`, its files checked through:
    only names `allowed` says it has, none bigger than `max_bytes` in all.
    BackupError when it isn't one (or is another app's)."""
    if not zipfile.is_zipfile(upload):
        raise BackupError(f"That isn't a {app} backup: choose the .zip a backup was saved as.")
    try:
        with zipfile.ZipFile(upload) as zf:
            names = zf.namelist()
            if MANIFEST not in names:
                if "station-studio-backup.json" in names:
                    raise BackupError("That's a Station Studio backup: restore it in Station Studio.")
                raise BackupError(f"That .zip isn't a {app} backup.")
            if zf.getinfo(MANIFEST).file_size > MANIFEST_MAX:
                raise BackupError(f"That .zip isn't a {app} backup.")
            try:
                manifest = json.loads(zf.read(MANIFEST))
            except ValueError as exc:
                raise BackupError("That backup's description can't be read: it may be damaged.") from exc
            if not isinstance(manifest, dict) or not isinstance(manifest.get("format"), int):
                raise BackupError(f"That .zip isn't a {app} backup.")
            made_by = manifest.get("app")
            if made_by != app:
                raise BackupError(f"That's a {made_by} backup: restore it in {made_by}." if made_by in _APPS
                                  else f"That .zip isn't a {app} backup.")
            if manifest["format"] > FORMAT:
                raise BackupError(f"That backup was made by a newer {app} ({manifest.get('version')}): "
                                  f"update {app}, then restore it.")
            files: dict[str, bytes] = {}
            total = 0
            for info in zf.infolist():
                if info.filename == MANIFEST or info.is_dir():
                    continue
                name = _safe(info.filename)
                if not allowed(name):
                    raise BackupError(f"That backup has a file it shouldn't: {name}")
                total += info.file_size
                if total > max_bytes:
                    raise BackupError(f"That backup is too big to be a {app} backup.")
                data = zf.read(info)
                if len(data) != info.file_size:
                    raise BackupError("That backup is damaged: it can't be read.")
                files[name] = data
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error) as exc:
        raise BackupError("That backup is damaged: it can't be read.") from exc
    except OSError as exc:
        raise BackupError(f"Couldn't read the backup: {exc}") from exc
    return Contents(manifest=manifest, files=files)


def save_before(folder: Path, write: Callable[[Path], None], now: _dt.datetime | None = None,
                keep: int = KEPT) -> Path:
    """What's there now, as a backup in `folder` (`write` makes it at the
    path given), before a restore replaces it: the last `keep` kept.
    BackupError when it can't be, so nothing should be replaced."""
    stamp = (now or _dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    out = folder / f"before-restore-{stamp}.zip"
    n = 1
    while out.exists():
        n += 1
        out = folder / f"before-restore-{stamp}-{n}.zip"
    try:
        write(out)
    except (BackupError, OSError) as exc:
        raise BackupError(f"Couldn't save what's here first, so nothing was restored. {exc}") from exc
    try:  # the older ones: tidying, which mustn't stop the restore
        kept = sorted((m.group(1), int(m.group(2) or 1), f)
                      for f in folder.iterdir() if (m := _BEFORE.fullmatch(f.name)))
        for *_, old in kept[:-keep]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return out


def write_file(path: Path, data: bytes) -> None:
    """`data` to `path`, under a temporary name moved into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class Waiting:
    """The one backup waiting to be restored: uploaded and said what's in
    it, restored (or not) by the next request. In memory: it's settings,
    small."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._id: str | None = None
        self._contents: Contents | None = None
        self.restoring = False

    def put(self, contents: Contents) -> str:
        with self._lock:
            if self.restoring:
                raise BackupError("A backup is being restored: try again in a moment.")
            self._id, self._contents = uuid.uuid4().hex, contents
            return self._id

    def forget(self, upload_id: str | None = None) -> None:
        with self._lock:
            if self.restoring:
                raise BackupError("A backup is being restored: try again in a moment.")
            if upload_id is None or upload_id == self._id:
                self._id, self._contents = None, None

    def take(self, upload_id: str) -> Contents:
        """The waiting one, for restoring: one at a time (release() after)."""
        with self._lock:
            if self.restoring:
                raise BackupError("A backup is being restored already.")
            if upload_id != self._id or self._contents is None:
                raise BackupError("That backup isn't waiting to be restored any more: choose it again.")
            self.restoring = True
            return self._contents

    def release(self, restored: bool) -> None:
        with self._lock:
            self.restoring = False
            if restored:
                self._id, self._contents = None, None
