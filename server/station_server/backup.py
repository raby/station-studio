"""Backing up Station Server, and restoring it: Settings › Backup.

A backup (station_appkit.backup's .zip) holds Station Server's settings
(config.json: its stations, alerts, phone access, Station Studio's link,
the website feed, the internet name), the stations' logos, and the weeks
Station Studio sent (weeks/, with weeks.json saying which is on air).
Not the music, the play logs or recordings, a station's own playlist
folder elsewhere, nor what it works out again by itself (loudness).

Passwords are left out unless asked for (Include passwords): the
stations' source and presenters' passwords, the alert email's, phone
access's, Station Studio's link code, the website's GitHub token and the
DuckDNS token. Restoring a backup without them keeps this computer's,
for the same station (by its id) or the same setting; what's still
missing is listed, to be entered again.

Restoring needs every station off air, and leaves them off: replaced in
place (no restart), after saving what's here as a backup in backups/
(the last few kept). The weeks Station Studio sent are put back in this
computer's own folder for them, wherever the backup's computer kept it.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import re
from pathlib import Path, PurePosixPath

from station_appkit import backup as kit
from station_appkit.backup import BackupError
from station_player.logos import is_name as is_logo_name

from station_server import __version__
from station_server.config import address_password, clean_station, same_server, without_password

APP = "Station Server"
CONFIG = "config.json"
WEEKS = "weeks.json"
MAX_BYTES = 512 * 1024**2  # settings, logos and weeks of playlists: far less
STATION_SECRETS = ("password", "test_password", "also_password", "live_password")
APP_SECRETS = ("remote_password", "studio_code", "feed_token", "duckdns_token")
_WEEK_FILE = re.compile(r"weeks/([\w-]{1,64})/(\d{1,4})(?:-v\d{1,4})?\.xml")
_STATION_ID = re.compile(r"[0-9A-Za-z_-]{1,64}")
# Which server each source password is for (the presenters' isn't one's)
_SERVER_OF = {"password": "server", "test_password": "test_server", "also_password": "also_server"}


def allowed(name: str) -> bool:
    return name in (CONFIG, WEEKS) or bool(_WEEK_FILE.fullmatch(name)) \
        or (name.startswith("logos/") and is_logo_name(name[len("logos/"):]))


def strip(data: dict) -> dict:
    """Settings without their passwords (and without this computer's own
    internet check, which isn't a setting)."""
    data = copy.deepcopy(data)
    for key in APP_SECRETS:
        data[key] = ""
    if isinstance(data.get("alerts"), dict):
        data["alerts"]["smtp_password"] = ""
    for st in data.get("stations") or []:
        for key in STATION_SECRETS:
            st[key] = ""
        for key in _SERVER_OF.values():  # one written into the address, too
            st[key] = without_password(str(st.get(key) or ""))
        for p in st.get("presenters") or []:
            p["password"] = ""
    return data


def keep_ours(data: dict, here) -> dict:
    """The backup's settings, with this computer's passwords (`here`, a
    config.Config) where the backup left them out: the same station's (by
    its id; a second server's only for the same server), the same
    presenter's, and the app's own. Its own passwords, when it has them,
    stay."""
    data = copy.deepcopy(data)
    for key in APP_SECRETS:
        if not data.get(key) and getattr(here, key):
            data[key] = getattr(here, key)
    alerts = data.get("alerts")
    if isinstance(alerts, dict) and not alerts.get("smtp_password") and here.alerts.smtp_password \
            and all(str(alerts.get(k) or "").strip().lower() == str(getattr(here.alerts, k) or "").strip().lower()
                    for k in ("smtp_host", "smtp_user")):
        alerts["smtp_password"] = here.alerts.smtp_password
    for st in data.get("stations") or []:
        ours = here.station(st.get("id")) if isinstance(st, dict) else None
        if ours is None:
            continue
        for server in _SERVER_OF.values():
            theirs = str(st.get(server) or "")
            if not address_password(theirs) and address_password(getattr(ours, server)) \
                    and same_server(theirs, getattr(ours, server)):
                st[server] = getattr(ours, server)  # ours, with its password written in
        for key in STATION_SECRETS:
            if st.get(key) or not getattr(ours, key):
                continue
            server = _SERVER_OF.get(key)
            if server and not same_server(str(st.get(server) or ""), getattr(ours, server)):
                continue  # another server: ours isn't its password (and isn't to be sent there)
            st[key] = getattr(ours, key)
        had = {p.get("id"): p.get("password") for p in ours.presenters}
        for p in st.get("presenters") or []:
            if isinstance(p, dict) and not p.get("password") and had.get(p.get("id")):
                p["password"] = had[p.get("id")]
    return data


def has_passwords(data: dict) -> bool:
    alerts = data.get("alerts") if isinstance(data.get("alerts"), dict) else {}
    return any(data.get(k) for k in APP_SECRETS) or bool(alerts.get("smtp_password")) or any(
        any(st.get(k) for k in STATION_SECRETS) or any(p.get("password") for p in st.get("presenters") or [])
        or any(address_password(str(st.get(k) or "")) for k in _SERVER_OF.values())
        for st in data.get("stations") or [] if isinstance(st, dict))


def files(app, passwords: bool = False) -> tuple[dict[str, bytes], dict]:
    """What a backup of `app` (onair.ServerApp) holds, and the words on it
    for the page."""
    data = app.store.data()
    data["net_check"] = {}
    if not passwords:
        data = strip(data)
    out = {CONFIG: json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")}
    home = app.store.home
    weeks = home / WEEKS
    if weeks.is_file():
        out[WEEKS] = weeks.read_bytes()
    folder = home / "weeks"
    if folder.is_dir():
        for station in sorted(p for p in folder.iterdir() if p.is_dir()):
            for name, blob in kit.folder_files(station, f"weeks/{station.name}").items():
                if allowed(name):
                    out[name] = blob
    out.update(kit.folder_files(app.logos.folder, "logos", lambda p: is_logo_name(p.name)))
    return out, describe(data, out, home)


def describe(data: dict, out: dict[str, bytes], home: Path | str | None = None) -> dict:
    """The words on a backup, for the page to say what's in it."""
    stations = [st for st in data.get("stations") or [] if isinstance(st, dict)]
    return {
        "stations": [str(st.get("name") or "") for st in stations],
        # (a week's earlier versions, 013-v2.xml, are the same week)
        "weeks": len({m.groups() for name in out if (m := _WEEK_FILE.fullmatch(name))}),
        "logos": sum(1 for name in out if name.startswith("logos/")),
        "passwords": has_passwords(data),
        # where its own weeks were, to put them in this computer's (restore)
        "home": str(home) if home else None,
    }


def make(app, passwords: bool = False, now: _dt.datetime | None = None) -> bytes:
    out, about = files(app, passwords)
    return kit.to_bytes(app=APP, version=__version__, files=out, about=about, now=now)


def _pack_here(app, out: Path, now) -> None:
    data, about = files(app, passwords=True)
    kit.pack(out, app=APP, version=__version__, files=data, about=about, now=now)


def read(upload: Path) -> kit.Contents:
    """A backup, checked through: BackupError saying why it can't be
    restored, if it can't."""
    contents = kit.unpack(upload, app=APP, allowed=allowed, max_bytes=MAX_BYTES)
    data = contents.json(CONFIG) if CONFIG in contents.files else None
    if not isinstance(data, dict):
        raise BackupError("That backup has no settings in it.")
    stations = data.get("stations") if data.get("stations") is not None else []
    if not isinstance(stations, list):
        raise BackupError("That backup's stations can't be read: it may be damaged.")
    ids: set[str] = set()
    for raw in stations:
        try:
            if not isinstance(raw, dict):
                raise ValueError("it isn't one")
            sid = str(raw.get("id") or "")
            # (names its play log and weeks folder, and the page's address for it)
            if sid and not _STATION_ID.fullmatch(sid):
                raise ValueError("its id isn't one Station Server makes")
            if sid in ids:
                raise ValueError("another station has the same id")
            if sid:  # (one without is given a new id)
                ids.add(sid)
            clean_station(raw, passwords_needed=False, check_addresses=False)
        except ValueError as exc:
            name = raw.get("name") if isinstance(raw, dict) else None
            raise BackupError(f"A station in that backup ({name or 'without a name'}) can't be read: {exc}") from exc
    if WEEKS in contents.files and not isinstance(contents.json(WEEKS), dict):
        raise BackupError(f"That backup's {WEEKS} can't be read: it may be damaged.")
    home = contents.about.get("home") if isinstance(contents.about.get("home"), str) else None
    contents.manifest["about"] = describe(data, contents.files, home)  # from what's in it
    return contents


def what(contents: kit.Contents, name: str | None = None) -> dict:
    """What a read backup is, for the page to ask before restoring."""
    m = contents.manifest
    about = {k: v for k, v in contents.about.items() if k != "home"}
    return {"name": name, "created": m.get("created") if isinstance(m.get("created"), str) else None,
            "version": m.get("version") if isinstance(m.get("version"), str) else None, **about}


def moved_home(path: str, theirs: str | None, ours: Path) -> str:
    """A station's playlist in the backup's computer's own weeks folder,
    as this computer's; any other path as it was."""
    if not path or not theirs:
        return path
    for sep in ("/", "\\"):
        prefix = theirs.rstrip("/\\") + sep + "weeks" + sep
        if path.startswith(prefix):
            rest = path[len(prefix):].replace("\\", "/")
            parts = PurePosixPath(rest).parts
            if len(parts) == 1 and re.fullmatch(r"[\w-]{1,64}", parts[0]):
                return str(ours / "weeks" / parts[0])
    return path


def restore(app, contents: kit.Contents, now: _dt.datetime | None = None) -> dict:
    """Replace Station Server's settings, logos and Station Studio's weeks
    with the backup's (every station off air), after saving what's here.
    What happened, in words."""
    saved: list[Path] = []

    def before() -> None:  # once nothing else can change (restore_settings)
        saved.append(kit.save_before(app.store.home / "backups", lambda out: _pack_here(app, out, now), now))

    home = contents.about.get("home") if isinstance(contents.about.get("home"), str) else None
    data = contents.json(CONFIG)
    for st in data.get("stations") or []:
        if isinstance(st, dict) and isinstance(st.get("playlist"), str):
            st["playlist"] = moved_home(st["playlist"], home, app.store.home)
    weeks = {name[len("weeks/"):]: blob for name, blob in contents.files.items() if name.startswith("weeks/")}
    logos = {name[len("logos/"):]: blob for name, blob in contents.files.items() if name.startswith("logos/")}
    try:
        notes = app.restore_settings(data, contents.files.get(WEEKS), weeks, logos, before=before)
    except OSError as exc:
        if not saved:
            raise BackupError(f"What's here couldn't be saved first ({exc}), so nothing was restored.") from exc
        raise BackupError(f"Restoring stopped part way: {exc}. What was here before is saved as a "
                          f"backup, to restore instead: {saved[0]}") from exc
    return {"saved": str(saved[0]), "notes": notes}
