"""Backing up Station Player, and restoring it: Settings › Backup.

A backup (station_appkit.backup's .zip) holds the player's settings
(config.json: its music folders and playlists, radio stations, alarms,
how it plays and looks), My playlists, and the stations' own logos.
Not the music, recordings or play log, nor what it works out again by
itself (tags, loudness, the Home page's picks).

The phone remote's link is a password of sorts: anyone with it can work
the player from the home network. It's left out unless asked (Include
passwords); restoring a backup without it keeps this player's link, so
a phone already paired stays paired.

Restoring replaces those, after saving what's here as a backup in
backups/ (the last few kept), and carries on without a restart: the
library is read again, the phone remote started or stopped to match.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
from pathlib import Path

from station_appkit import backup as kit
from station_appkit.backup import BackupError

from station_player import __version__
from station_player.config import config_from_json
from station_player.logos import is_name as is_logo_name

APP = "Station Player"
CONFIG = "config.json"
PLAYLISTS = "my-playlists.json"
MAX_BYTES = 64 * 1024**2  # settings, playlists and small logos: far less


def allowed(name: str) -> bool:
    return name in (CONFIG, PLAYLISTS) or (name.startswith("logos/") and is_logo_name(name[len("logos/"):]))


def files(app, passwords: bool = False) -> tuple[dict[str, bytes], dict]:
    """What a backup of `app` (server.PlayerApp) holds, and the words on
    it for the page."""
    with app._lock:
        cfg = copy.deepcopy(app.store.config)
    data = cfg.to_json()
    kept = passwords and bool(cfg.remote_token)
    if not passwords:
        data["remote_token"] = ""
    out = {CONFIG: json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")}
    mine = app.my_playlists.path
    if mine is not None and mine.is_file():
        out[PLAYLISTS] = mine.read_bytes()
    out.update(kit.folder_files(app.logos.folder, "logos", lambda p: is_logo_name(p.name)))
    return out, describe(data, out, passwords=kept)


def describe(data: dict, out: dict[str, bytes], passwords: bool) -> dict:
    """The words on a backup: counts, for the page to say what's in it,
    from the settings as the player will take them (tidied: an odd value
    in a backup is counted as what it becomes, not taken at its word)."""
    cfg = config_from_json(data)
    try:
        playlists = json.loads(out[PLAYLISTS]).get("playlists") if PLAYLISTS in out else []
    except (ValueError, AttributeError):
        playlists = []
    return {
        "stations": len(cfg.stations),
        "playlists": len(playlists) if isinstance(playlists, list) else 0,
        "music": len(cfg.music_folders) + len(cfg.playlist_sources),
        "alarms": len(cfg.alarms),
        "logos": sum(1 for name in out if name.startswith("logos/")),
        "passwords": passwords,
    }


def make(app, passwords: bool = False, now: _dt.datetime | None = None) -> bytes:
    """A backup of `app`, to download."""
    out, about = files(app, passwords)
    return kit.to_bytes(app=APP, version=__version__, files=out, about=about, now=now)


def _pack_here(app, out: Path, now: _dt.datetime | None) -> None:
    data, about = files(app, passwords=True)
    kit.pack(out, app=APP, version=__version__, files=data, about=about, now=now)


def read(upload: Path) -> kit.Contents:
    """A backup, checked through: BackupError saying why it can't be
    restored, if it can't."""
    contents = kit.unpack(upload, app=APP, allowed=allowed, max_bytes=MAX_BYTES)
    data = contents.json(CONFIG) if CONFIG in contents.files else None
    if not isinstance(data, dict):
        raise BackupError("That backup has no settings in it.")
    if PLAYLISTS in contents.files:
        mine = contents.json(PLAYLISTS)
        if not isinstance(mine, dict) or not isinstance(mine.get("playlists"), list):
            raise BackupError(f"That backup's {PLAYLISTS} can't be read: it may be damaged.")
    # The page's words from what's in it, not what it says is in it.
    contents.manifest["about"] = describe(data, contents.files, passwords=bool(data.get("remote_token")))
    return contents


def what(contents: kit.Contents, name: str | None = None) -> dict:
    """What a read backup is, for the page to ask before restoring."""
    m = contents.manifest
    return {"name": name, "created": m.get("created") if isinstance(m.get("created"), str) else None,
            "version": m.get("version") if isinstance(m.get("version"), str) else None, **contents.about}


def restore(app, contents: kit.Contents, now: _dt.datetime | None = None) -> dict:
    """Replace the player's settings, My playlists and logos with the
    backup's, after saving what's here (with its remote link, as it stays
    on this computer). What happened, in words."""
    saved = kit.save_before(app.store.home / "backups", lambda out: _pack_here(app, out, now), now)
    data = contents.json(CONFIG)
    notes = app.restore_settings(data, contents.files.get(PLAYLISTS),
                                 {name[len("logos/"):]: blob for name, blob in contents.files.items()
                                  if name.startswith("logos/")})
    cfg = config_from_json(data)
    missing = [p for p in cfg.music_folders + cfg.playlist_sources if not Path(p).expanduser().exists()]
    if missing:
        shown = ", ".join(missing[:3]) + (f" and {len(missing) - 3} more" if len(missing) > 3 else "")
        notes.append(f"Some of the music from the backup isn't on this computer ({shown}): "
                     "change where it is in Settings › Music.")
    return {"saved": str(saved), "notes": notes}
