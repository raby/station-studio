"""Settings › Backup: a backup of Station Server's settings, logos and
Station Studio's weeks, and restoring one, every station off air, without
a restart (backup.py)."""
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from station_appkit import backup as kit
from station_server import backup
from station_server.config import ConfigStore, clean_station, needs_passwords
from station_server.studiolink import LinkRefused, receive_week
from test_app import api  # noqa: F401 (fixture)
from test_keep_an_eye import call as phone_call, free_port

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
H = {"X-Station-Server": "1"}


def raw(api, method, path, body=None, headers=None):  # noqa: F811
    req = urllib.request.Request(api.base + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read(), exc.headers


def download(api, passwords=False):  # noqa: F811
    status, body, headers = raw(api, "GET", "/api/backup" + ("?passwords=1" if passwords else ""))
    assert status == 200, body
    return body, headers


def upload(api, data, name="Station Server backup.zip"):  # noqa: F811
    status, body, _ = raw(api, "POST", f"/api/backup/inspect?name={name.replace(' ', '%20')}", data,
                          {**H, "Content-Type": "application/zip"})
    return status, json.loads(body)


def restore(api, upload_id):  # noqa: F811
    status, body = api("/api/backup/restore", {"id": upload_id})
    return status, body


def settings_of(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return json.loads(zf.read("config.json"))


def unpacked(blob: bytes) -> bytes:
    """Everything in a backup, uncompressed: to look for a password in."""
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return b"".join(zf.read(name) for name in zf.namelist())


STATION = {"name": "Rebirth Classics", "server": "icecast://source@stream.example.com:8000/classics",
           "password": "src-pass-1", "also_server": "shoutcast://other.example.com:8010",
           "also_password": "also-pass-2", "live": True, "live_password": "live-pass-3",
           "presenters": [{"name": "Ana", "password": "ana-pass-4"}]}


def a_station(api, **kw):  # noqa: F811
    status, body = api("/api/stations", {**STATION, **kw})
    assert status == 200, body
    return body["id"]


def with_secrets(api):  # noqa: F811
    sid = a_station(api)
    app = api.app
    cfg = app.config
    cfg.alerts.smtp_host, cfg.alerts.smtp_user, cfg.alerts.smtp_password = "smtp.example.com", "rob@example.com", "smtp-5"
    cfg.remote_password, cfg.studio_code, cfg.feed_token = "remote-pass-6", "abcd-efgh-jkmn", "ghp_token7"
    cfg.duckdns_name, cfg.duckdns_token = "rebirth", "duck-8"
    cfg.net_check = {"ok": True, "at": "yesterday"}
    app.store.save()
    return sid


SECRETS = ["src-pass-1", "also-pass-2", "live-pass-3", "ana-pass-4", "smtp-5", "remote-pass-6", "abcd-efgh-jkmn",
           "ghp_token7", "duck-8"]


def test_a_backup_leaves_the_passwords_out_unless_asked(api):  # noqa: F811
    sid = with_secrets(api)
    weeks = api.app.store.home / "weeks" / sid
    weeks.mkdir(parents=True)
    (weeks / "013.xml").write_bytes(b"<plist/>")
    (weeks / "012-v2.xml").write_bytes(b"<plist/>")
    (weeks / "notes.txt").write_bytes(b"x")  # not a week's
    (api.app.store.home / "weeks.json").write_text(json.dumps({sid: {"on": "013.xml"}}))
    logo = api.app.logos.save(PNG)
    blob, headers = download(api)
    assert b"src-pass-1" in (api.app.store.home / "config.json").read_bytes()  # (here, it is)
    assert headers["Content-Type"] == "application/zip"
    assert 'filename="Station Server backup ' in headers["Content-Disposition"]
    assert headers["Content-Disposition"].count(".zip") == 2  # (plain, and UTF-8)
    for secret in SECRETS:
        assert secret.encode() not in unpacked(blob), secret
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = set(zf.namelist())
        about = json.loads(zf.read("backup.json"))["about"]
    assert {"config.json", "weeks.json", f"weeks/{sid}/013.xml", f"weeks/{sid}/012-v2.xml", f"logos/{logo}"} <= names
    assert f"weeks/{sid}/notes.txt" not in names
    assert settings_of(blob)["net_check"] == {}  # this computer's own
    assert about["stations"] == ["Rebirth Classics"] and about["weeks"] == 2 and not about["passwords"]
    assert about["home"] == str(api.app.store.home)
    blob, _ = download(api, passwords=True)
    for secret in SECRETS:
        assert secret.encode() in unpacked(blob), secret
    assert json.loads(zipfile.ZipFile(io.BytesIO(blob)).read("backup.json"))["about"]["passwords"]


def test_restoring_puts_it_back_off_air_and_keeps_whats_here(api):  # noqa: F811
    app = api.app
    sid = with_secrets(api)
    weeks = app.store.home / "weeks" / sid
    weeks.mkdir(parents=True)
    (weeks / "013.xml").write_bytes(b"<plist>13</plist>")
    app.save_station({"playlist": str(weeks)}, sid)
    blob, _ = download(api)
    # Then it changes.
    app.save_station({"name": "Renamed"}, sid)
    other = a_station(api, name="Another", live=False, live_password="", presenters=[], also_server="")
    (weeks / "013.xml").unlink()
    status, got = upload(api, blob)
    assert status == 200, got
    assert got["stations"] == ["Rebirth Classics"] and got["weeks"] == 1 and got["name"] == "Station Server backup.zip"
    assert "home" not in got
    assert [s.name for s in app.config.stations] == ["Renamed", "Another"]  # nothing replaced yet
    status, done = restore(api, got["id"])
    assert status == 200, done
    assert [s.name for s in app.config.stations] == ["Rebirth Classics"] and other not in app.runners
    st = app.config.station(sid)
    # This computer's passwords for the same station, and the app's own.
    assert (st.password, st.also_password, st.live_password) == ("src-pass-1", "also-pass-2", "live-pass-3")
    assert [p["password"] for p in st.presenters] == ["ana-pass-4"]
    cfg = app.config
    assert (cfg.alerts.smtp_password, cfg.remote_password, cfg.feed_token, cfg.duckdns_token) == \
        ("smtp-5", "remote-pass-6", "ghp_token7", "duck-8")
    assert not st.on_air and app.runners[sid].state not in ("starting", "on", "waiting")
    assert (weeks / "013.xml").read_bytes() == b"<plist>13</plist>"
    assert done["notes"] == []
    # What was here is a backup too, with its passwords (it stays on this computer).
    saved = backup.read(Path(done["saved"]))
    assert [s["name"] for s in saved.json("config.json")["stations"]] == ["Renamed", "Another"]
    assert saved.json("config.json")["stations"][0]["password"] == "src-pass-1"
    # And it's as Station Server reads it at start, too.
    again = ConfigStore(app.store.home).config
    assert [s.name for s in again.stations] == ["Rebirth Classics"] and again.station(sid).password == "src-pass-1"


def test_another_computers_backup_without_passwords_asks_for_them(api, tmp_path):  # noqa: F811
    """Its stations aren't this computer's: kept (a station without its
    passwords isn't left out, now or at the next start), and listed."""
    app = api.app
    elsewhere = dict(STATION, id="their0station", password="", also_password="", live_password="",
                     presenters=[{"id": "p1", "name": "Ana", "password": ""}], playlist="/Users/someone/Music/Gone")
    settings = {"stations": [elsewhere], "remote": True, "feed": True, "feed_repo": "rob/station",
                "studio_link": True, "duckdns_name": "rebirth",
                "alerts": {"smtp_host": "smtp.example.com", "smtp_user": "rob@example.com", "email_to": "rob@example.com"}}
    bundle = kit.to_bytes(app="Station Server", version="0.29.0", files={"config.json": json.dumps(settings).encode()})
    status, got = upload(api, bundle)
    assert status == 200, got
    status, done = restore(api, got["id"])
    assert status == 200, done
    st = app.config.station("their0station")
    assert st is not None and needs_passwords(st) and st.also_server and not st.also_password
    assert not app.config.remote and not app.config.feed  # off, without their passwords
    assert app.config.studio_link and app.config.studio_code  # a new code
    assert done["notes"] == [
        "Phone access is off: set its password in Settings › Phone access to turn it on again.",
        "The website feed is off: give the GitHub token again in Settings › Website.",
        "DuckDNS is off: give its token again in Settings › Internet (this backup left it out).",
        "Station Studio's link has a new code: link Station Studio again with it (Settings › Station Studio).",
        "Enter the alert email's password again in Settings › Alerts: this backup left it out.",
        "Enter the passwords again for Rebirth Classics (Edit › Server and Edit › Live shows): this backup left them out.",
        "The playlist for Rebirth Classics isn't on this computer: choose it in Edit › Station.",
    ]
    assert ConfigStore(app.store.home).config.station("their0station") is not None  # at the next start too
    # The page still asks for them when the station's saved.
    with pytest.raises(ValueError, match="password"):
        app.save_station({"name": "Rebirth Classics"}, "their0station")
    # Nor can it go on air without its source password: it would only be refused.
    with pytest.raises(ValueError, match="Enter the source password first"):
        app.set_on_air("their0station", True)
    # The DuckDNS name without its token is kept, off, and holds up no other setting.
    app.save_settings({"appearance": "dark"})
    assert app.config.appearance == "dark" and app.config.duckdns_name == "rebirth"
    with pytest.raises(ValueError, match="DuckDNS token"):
        app.save_settings({"duckdns_name": "rebirth", "duckdns_token": ""})


def test_studios_weeks_come_home(api, tmp_path):  # noqa: F811
    """Weeks Station Studio sent, kept in the backup's computer's own
    folder for them, are put in this computer's, and the station plays them."""
    app = api.app
    theirs = "/Users/someone-else/.station-server"
    settings = {"stations": [dict(STATION, id="s1", playlist=f"{theirs}/weeks/s1", also_server="")]}
    bundle = kit.to_bytes(app="Station Server", version="0.29.0",
                          files={"config.json": json.dumps(settings).encode(), "weeks/s1/013.xml": b"<plist/>",
                                 "weeks.json": b'{"s1": {}}'},
                          about={"home": theirs})
    status, done = restore(api, upload(api, bundle)[1]["id"])
    assert status == 200, done
    assert app.config.station("s1").playlist == str(app.store.home / "weeks" / "s1")
    assert (app.store.home / "weeks" / "s1" / "013.xml").read_bytes() == b"<plist/>"
    assert json.loads((app.store.home / "weeks.json").read_text()) == {"s1": {}}


@pytest.mark.parametrize("path, theirs, expected", [
    ("/Users/a/.station-server/weeks/s1", "/Users/a/.station-server", "HOME/weeks/s1"),
    ("C:\\Users\\a\\.station-server\\weeks\\s1", "C:\\Users\\a\\.station-server", "HOME/weeks/s1"),
    ("/Users/a/Music/Exports/rebirth", "/Users/a/.station-server", "/Users/a/Music/Exports/rebirth"),
    ("/Users/a/.station-server/weeks/s1/013.xml", "/Users/a/.station-server", "/Users/a/.station-server/weeks/s1/013.xml"),
    ("/Users/a/.station-server/weeks/../../x", "/Users/a/.station-server", "/Users/a/.station-server/weeks/../../x"),
    ("/anything", None, "/anything"),
])
def test_only_its_own_weeks_folder_moves(tmp_path, path, theirs, expected):
    # (this computer's own, written its own way: C:\\...\\weeks\\s1 on Windows)
    want = str(tmp_path / "weeks" / "s1") if expected == "HOME/weeks/s1" else expected
    assert backup.moved_home(path, theirs, tmp_path) == want


def test_a_backup_with_passwords_brings_them(api):  # noqa: F811
    app = api.app
    sid = with_secrets(api)
    blob, _ = download(api, passwords=True)
    app.config.station(sid).password = "changed-here"
    app.config.remote_password = "changed-too"
    app.store.save()
    got = upload(api, blob)[1]
    assert got["passwords"] is True
    assert restore(api, got["id"])[0] == 200
    assert app.config.station(sid).password == "src-pass-1" and app.config.remote_password == "remote-pass-6"


def test_another_second_server_doesnt_get_this_ones_password(api):  # noqa: F811
    app = api.app
    with_secrets(api)
    blob, _ = download(api)
    data = settings_of(blob)
    data["stations"][0]["also_server"] = "shoutcast://somewhere-else.example.com:8010"
    kept = backup.keep_ours(data, app.config)
    assert kept["stations"][0]["also_password"] == "" and kept["stations"][0]["password"] == "src-pass-1"
    data["alerts"]["smtp_user"] = "someone@else.com"  # another email account: not its password either
    assert backup.keep_ours(data, app.config)["alerts"]["smtp_password"] == ""


def test_not_while_a_station_is_on_air(api, monkeypatch):  # noqa: F811
    app = api.app
    sid = a_station(api)
    blob, _ = download(api)
    got = upload(api, blob)[1]
    monkeypatch.setattr(app.runners[sid], "state", "on")
    status, body = restore(api, got["id"])
    assert status == 409 and body["error"] == "Take every station off air first: Rebirth Classics is on air."
    assert not (app.store.home / "backups").exists()  # nothing saved, nothing replaced
    monkeypatch.undo()
    assert restore(api, got["id"])[0] == 200  # still waiting, to try again


def test_nothing_else_changes_while_its_restored(api, tmp_path):  # noqa: F811
    app = api.app
    sid = a_station(api, also_server="")
    with app._restoring:
        for change in (lambda: app.save_station({"name": "x"}, sid), lambda: app.set_on_air(sid, True),
                       lambda: app.delete_station(sid), lambda: app.save_settings({"appearance": "dark"}),
                       lambda: app.set_logo(sid, None)):
            with pytest.raises(ValueError, match="being restored from a backup"):
                change()
        with pytest.raises(LinkRefused, match="being restored") as refused:
            receive_week(app, sid, "013.xml", b"<plist/>")
        assert refused.value.status == 503
        with pytest.raises(kit.BackupError, match="being restored already"):
            app.restore_settings({}, None, {}, {})


def test_a_backup_is_only_for_the_stations_computer(api):  # noqa: F811
    status, body, _ = raw(api, "GET", "/api/backup", headers={"Sec-Fetch-Site": "cross-site"})
    assert status == 403
    app = api.app
    app.remote.host = "127.0.0.1"
    for _ in range(5):
        port = free_port()
        status, state = api("/api/settings", {"remote": True, "remote_password": "rebirth-2026", "remote_port": port})
        if state["remote"]["running"]:
            break
    status, body = phone_call(port, "/api/backup", password="rebirth-2026")
    assert status == 403 and b"station's computer" in body
    status, body = phone_call(port, "/api/backup/restore", {"id": "x"}, password="rebirth-2026")
    assert status == 403


def _zipped(members: dict[str, bytes]) -> bytes:
    """A .zip made by hand: one Station Server wouldn't make."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("make, words", [
    (lambda: b"hello", "That isn't a Station Server backup"),
    (lambda: kit.to_bytes(app="Station Player", version="1", files={}), "That's a Station Player backup: restore it in Station Player."),
    (lambda: kit.to_bytes(app="Station Server", version="1", files={}), "That backup has no settings in it."),
    (lambda: kit.to_bytes(app="Station Server", version="1", files={"config.json": b'{"stations": 3}'}),
     "That backup's stations can't be read"),
    (lambda: kit.to_bytes(app="Station Server", version="1",
                          files={"config.json": json.dumps({"stations": [{"name": "X", "bitrate": 9999}]}).encode()}),
     r"A station in that backup \(X\) can't be read: Bitrate"),
    (lambda: kit.to_bytes(app="Station Server", version="1",
                          files={"config.json": json.dumps({"stations": [{"name": "X", "id": "../../x"}]}).encode()}),
     r"A station in that backup \(X\) can't be read: its id isn't one Station Server makes"),
    (lambda: kit.to_bytes(app="Station Server", version="1", files={"config.json": json.dumps(
        {"stations": [{"name": "X", "id": "s1", "also_server": ""}, {"name": "Y", "id": "s1", "also_server": ""}]}).encode()}),
     r"\(Y\) can't be read: another station has the same id"),
    (lambda: _zipped({"backup.json": json.dumps({"format": 1, "app": "Station Server"}).encode(),
                      "config.json": b"{}", "weeks/../../evil.xml": b""}), "has a file it shouldn't"),
    (lambda: kit.to_bytes(app="Station Server", version="1",
                          files={"config.json": b"{}", "weeks/s1/notes.txt": b""}), "has a file it shouldn't"),
])
def test_what_isnt_a_backup_says_so(api, make, words):  # noqa: F811
    status, got = upload(api, make())
    assert status == 400 and re.search(words, got["error"]), got


def test_letting_go_of_a_chosen_backup(api):  # noqa: F811
    blob, _ = download(api)
    upload_id = upload(api, blob)[1]["id"]
    assert api("/api/backup/forget", {"id": upload_id}) == (200, {"ok": True})
    assert restore(api, upload_id)[0] == 409


def test_reading_the_settings_keeps_a_station_missing_its_passwords():
    """config.json from a backup without its passwords: the station's
    there to have them entered; the page still needs them to save it."""
    raw_station = dict(STATION, password="", also_password="", live_password="",
                       presenters=[{"id": "a", "name": "Ana", "password": ""}, {"id": "b", "name": "Ben", "password": ""}])
    st = clean_station(raw_station, passwords_needed=False)
    assert needs_passwords(st) and len(st.presenters) == 2
    with pytest.raises(ValueError):
        clean_station(raw_station)
    ok = clean_station(STATION)
    assert not needs_passwords(ok)


def test_a_password_written_into_the_address_is_left_out_too(api):  # noqa: F811
    """icecast://source:secret@host/mount works without the password
    field: it's a password all the same."""
    app = api.app
    sid = a_station(api, server="icecast://source:in-the-url-9@stream.example.com:8000/classics", password="",
                    also_server="shoutcast://:also-in-url-10@other.example.com:8010", also_password="also-pass-2")
    blob, _ = download(api)
    assert b"in-the-url-9" not in unpacked(blob) and b"also-in-url-10" not in unpacked(blob)
    st = settings_of(blob)["stations"][0]
    assert st["server"] == "icecast://source@stream.example.com:8000/classics"
    assert st["also_server"] == "shoutcast://other.example.com:8010"
    got = upload(api, blob)[1]
    assert got["passwords"] is False
    assert restore(api, got["id"])[0] == 200  # here: ours are kept, in the address as they were
    assert app.config.station(sid).server == "icecast://source:in-the-url-9@stream.example.com:8000/classics"
    assert not needs_passwords(app.config.station(sid))
    blob, _ = download(api, passwords=True)
    assert b"in-the-url-9" in unpacked(blob) and upload(api, blob)[1]["passwords"] is True


def test_another_server_doesnt_get_this_ones_source_password(api):  # noqa: F811
    app = api.app
    with_secrets(api)
    data = settings_of(download(api)[0])
    data["stations"][0]["server"] = "icecast://source@another-host.example.com:8000/classics"
    assert backup.keep_ours(data, app.config)["stations"][0]["password"] == ""
    data["stations"][0]["server"] = "ICECAST://source@Stream.example.com:8000/classics"  # the same, written differently
    assert backup.keep_ours(data, app.config)["stations"][0]["password"] == "src-pass-1"


def test_a_weeks_versions_are_one_week(api):  # noqa: F811
    files = {"weeks/s1/013.xml": b"", "weeks/s1/013-v2.xml": b"", "weeks/s1/012.xml": b"", "weeks/s2/013.xml": b""}
    assert backup.describe({}, files)["weeks"] == 3


def test_a_restore_that_stops_part_way_says_where_the_old_ones_are(api, monkeypatch):  # noqa: F811
    app = api.app
    a_station(api)
    got = upload(api, download(api)[0])[1]

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(app.store, "replace", full)
    status, body = restore(api, got["id"])
    assert status == 409 and body["error"].startswith("Restoring stopped part way: [Errno 28] No space left on device.")
    saved = list((app.store.home / "backups").glob("before-restore-*.zip"))
    assert len(saved) == 1 and str(saved[0]) in body["error"]
    monkeypatch.setattr(kit, "save_before", full)  # and when even that can't be saved, nothing changes
    status, body = restore(api, got["id"])
    assert status == 409 and body["error"] == "What's here couldn't be saved first ([Errno 28] No space left on device), " \
        "so nothing was restored."


def test_the_weeks_stay_if_theirs_cant_be_put_in_place(api, monkeypatch):  # noqa: F811
    app = api.app
    mine = app.store.home / "weeks" / "s1"
    mine.mkdir(parents=True)
    (mine / "013.xml").write_bytes(b"mine")
    real = Path.replace

    def refuse(self, target):
        if self.name == ".weeks-restoring":
            raise OSError("in use")
        return real(self, target)
    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(OSError):
        app._put_weeks({"s1/013.xml": b"theirs"}, None)
    assert (mine / "013.xml").read_bytes() == b"mine"


def test_restored_settings_are_kept_whatever_saves_after(api):  # noqa: F811
    """Put in place in memory, not written and read back: a save from
    elsewhere (the internet check finishing) saves the restored ones."""
    app = api.app
    a_station(api)
    got = upload(api, kit.to_bytes(app="Station Server", version="0.29.0",
                                   files={"config.json": json.dumps({"stations": [], "appearance": "dark"}).encode()}))[1]
    assert restore(api, got["id"])[0] == 200
    app.store.save()
    again = ConfigStore(app.store.home).config
    assert again.stations == [] and again.appearance == "dark"


def test_logos_no_station_uses_are_tidied_away(api, monkeypatch):  # noqa: F811
    app = api.app
    sid = a_station(api)
    blob, _ = download(api)  # no logo
    app.set_logo(sid, PNG)
    ours = app.config.station(sid).logo
    monkeypatch.setattr(app.logos, "grace", 0)
    got = upload(api, blob)[1]
    assert restore(api, got["id"])[0] == 200
    assert not (app.logos.folder / ours).exists()
    saved = next((app.store.home / "backups").glob("before-restore-*.zip"))
    assert f"logos/{ours}" in zipfile.ZipFile(saved).namelist()  # still there to go back to


def test_no_backup_while_one_is_restored(api):  # noqa: F811
    with api.app._restoring:
        status, body, _ = raw(api, "GET", "/api/backup")
    assert status == 409 and b"being restored" in body


def test_a_backup_with_a_server_saved_before_its_port_was_checked_restores(api):  # noqa: F811
    """Saving checks a server's port now; a backup from before may hold one
    that's wrong. It restores (and says what's wrong going on air), rather
    than refusing the whole backup."""
    app = api.app
    sid = a_station(api, live=False, live_password="", presenters=[], also_server="")
    app.config.station(sid).server = "shoutcast://stream.example.com:99999"  # as saved before the check
    app.store.save()
    blob, _ = download(api)
    status, got = upload(api, blob)
    assert status == 200, got
    status, done = restore(api, got["id"])
    assert status == 200, done
    assert app.config.station(sid).server == "shoutcast://stream.example.com:99999"
