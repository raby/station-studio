"""Settings › Backup: a backup of Station Player's settings, My playlists
and logos, and restoring one without a restart (backup.py)."""
import http.client
import io
import json
import socket
import threading
import zipfile
from pathlib import Path

import pytest

from conftest import write_itunes_xml, write_wav
from station_appkit import backup as kit
from station_player import backup
from station_player.config import ConfigStore
from station_player.server import PlayerApp, make_server

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
H = {"X-Station-Player": "1"}


@pytest.fixture
def running(tmp_path):
    song = write_wav(tmp_path / "music" / "song.wav", frames=4000)
    write_itunes_xml(tmp_path / "exports" / "001.xml",
                     [{"Track ID": 1, "Name": "Song", "Persistent ID": "P1", "Location": song.as_uri()}],
                     [{"Name": "Week 1", "Playlist Items": [{"Track ID": 1}]}])
    store = ConfigStore()
    store.config.playlist_sources = [str(tmp_path / "exports")]
    store.config.remote_token = "tok-" + "a" * 20
    app = PlayerApp(store)
    server = make_server(app, port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield app, server.server_address[1], tmp_path
    if app.remote_server is not None:
        app.remote_server.stop()
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, raw=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = {"Host": f"127.0.0.1:{port}", **(headers or {})}
    if body is not None:
        raw = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    conn.request(method, path, body=raw, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def download(port, passwords=False):
    resp, data = call(port, "GET", "/api/backup" + ("?passwords=1" if passwords else ""))
    assert resp.status == 200, data
    return resp, data


def upload(port, data, name="Station Player backup.zip"):
    resp, body = call(port, "POST", f"/api/backup/inspect?name={name.replace(' ', '%20')}", raw=data,
                      headers={**H, "Content-Type": "application/zip"})
    return resp.status, json.loads(body)


def restore(port, upload_id):
    resp, body = call(port, "POST", "/api/backup/restore", body={"id": upload_id}, headers=H)
    return resp.status, json.loads(body)


def test_a_backup_has_the_settings_playlists_and_logos(running):
    app, port, tmp = running
    logo = app.logos.save(PNG)
    app.store.config.stations.append({"name": "My Station", "url": "https://example.com/s", "logo": logo})
    app.store.save()
    app.my_playlists.create("Road trip", [])
    resp, data = download(port)
    assert resp.getheader("Content-Type") == "application/zip"
    disposition = resp.getheader("Content-Disposition")
    assert 'filename="Station Player backup ' in disposition and disposition.count(".zip") == 2  # (plain, UTF-8)
    assert ".zip.zip" not in disposition
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = set(zf.namelist())
        settings = json.loads(zf.read("config.json"))
        about = json.loads(zf.read("backup.json"))["about"]
    assert {"backup.json", "config.json", f"logos/{logo}"} <= names
    assert settings["remote_token"] == ""  # the phone remote's link: left out
    assert any(s["name"] == "My Station" for s in settings["stations"])
    assert about["stations"] == len(settings["stations"]) and about["logos"] == 1 and not about["passwords"]
    assert about["playlists"] == 1 and "my-playlists.json" in names
    _, data = download(port, passwords=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert json.loads(zf.read("config.json"))["remote_token"] == "tok-" + "a" * 20
        assert json.loads(zf.read("backup.json"))["about"]["passwords"] is True


def test_restoring_puts_it_all_back_without_a_restart(running):
    app, port, tmp = running
    _, before = download(port)
    stations = list(app.store.config.stations)
    # Then it all changes.
    with app._change() as cfg:
        cfg.stations = [{"name": "Other", "url": "https://example.com/other"}]
        cfg.playlist_sources = []
    assert not app.library.tracks
    status, got = upload(port, before)
    assert status == 200, got
    assert got["name"] == "Station Player backup.zip" and got["stations"] == len(stations)
    assert got["created"] and got["version"]
    assert app.store.config.stations[0]["name"] == "Other"  # nothing replaced yet
    status, done = restore(port, got["id"])
    assert status == 200, done
    assert [s["url"] for s in app.store.config.stations] == [s["url"] for s in stations]
    assert app.library.tracks  # read again
    assert json.loads((app.store.home / "config.json").read_text())["stations"] == app.store.config.stations
    # This player's phone link stays (the backup left it out).
    assert app.store.config.remote_token == "tok-" + "a" * 20
    saved = backup.read(Path(done["saved"]))
    assert saved.json("config.json")["stations"][0]["name"] == "Other"  # what was here, to go back to
    assert saved.json("config.json")["remote_token"] == "tok-" + "a" * 20  # kept on this computer, so with it
    assert done["notes"] == []
    status, again = restore(port, got["id"])
    assert status == 409 and "choose it again" in again["error"]


def test_my_playlists_and_logos_come_back(running):
    app, port, tmp = running
    mine = app.my_playlists.path
    app.my_playlists.create("Road trip", [])
    logo = app.logos.save(PNG)
    _, data = download(port)
    mine.unlink()
    (app.logos.folder / logo).unlink()
    app.my_playlists = type(app.my_playlists)(mine)
    upload_id = upload(port, data)[1]["id"]
    assert restore(port, upload_id)[0] == 200
    assert json.loads(mine.read_text())["playlists"][0]["name"] == "Road trip"
    assert [p["name"] for p in app.my_playlists.all()] == ["Road trip"]
    assert (app.logos.folder / logo).read_bytes() == PNG


def test_a_backup_with_the_remote_link_brings_it(running):
    """Include passwords: the backup's link replaces this one, and a phone
    paired here is told to pair again."""
    app, port, tmp = running
    app.store.config.remote_token = "tok-" + "b" * 20
    app.store.save()
    _, data = download(port, passwords=True)
    app.store.config.remote_token = "tok-" + "c" * 20
    app.store.save()
    upload_id = upload(port, data)[1]
    assert upload_id["passwords"] is True
    assert restore(port, upload_id["id"])[0] == 200
    assert app.store.config.remote_token == "tok-" + "b" * 20


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_phone_remote_moves_to_the_backups_port(running):
    app, port, tmp = running
    first, second = _free_port(), _free_port()
    app.store.config.remote_port = first
    app.set_remote(True)
    assert app.remote_server is not None and app.remote_server.port == first
    app.store.config.remote_port = second
    app.store.save()
    _, data = download(port)
    app.store.config.remote_port = first
    app.store.save()
    assert restore(port, upload(port, data)[1]["id"])[0] == 200
    assert app.remote_server is not None and app.remote_server.port == second
    _, data = download(port)
    app.set_remote(True)
    off = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("config.json"))
    off["remote"] = False
    bundle = kit.to_bytes(app="Station Player", version="1", files={"config.json": json.dumps(off).encode()})
    assert restore(port, upload(port, bundle)[1]["id"])[0] == 200
    assert app.remote_server is None


def test_music_not_on_this_computer_is_mentioned(running):
    app, port, tmp = running
    settings = {"music_folders": ["/Volumes/Gone/Music"], "playlist_sources": [str(tmp / "exports")]}
    bundle = kit.to_bytes(app="Station Player", version="1", files={"config.json": json.dumps(settings).encode()})
    status, done = restore(port, upload(port, bundle)[1]["id"])
    assert status == 200
    assert done["notes"] == ["Some of the music from the backup isn't on this computer (/Volumes/Gone/Music): "
                             "change where it is in Settings › Music."]


@pytest.mark.parametrize("data, words", [
    (b"hello", "That isn't a Station Player backup"),
    (kit.to_bytes(app="Station Server", version="1", files={}), "That's a Station Server backup: restore it in Station Server."),
    (kit.to_bytes(app="Station Player", version="1", files={}), "That backup has no settings in it."),
    (kit.to_bytes(app="Station Player", version="1", files={"config.json": b"[]"}), "That backup has no settings in it."),
    (kit.to_bytes(app="Station Player", version="1", files={"config.json": b"{}", "my-playlists.json": b"{}"}),
     "my-playlists.json can't be read"),
])
def test_what_isnt_a_backup_says_so(running, data, words):
    app, port, tmp = running
    status, got = upload(port, data)
    assert status == 400 and words in got["error"]


def test_a_backup_upload_needs_the_players_header_and_a_body(running):
    app, port, tmp = running
    resp, _ = call(port, "POST", "/api/backup/inspect", raw=b"PK", headers={"Content-Type": "application/zip"})
    assert resp.status == 403
    resp, body = call(port, "POST", "/api/backup/inspect", raw=b"", headers=H)
    assert resp.status == 400 and json.loads(body)["error"] == "Choose a backup to restore"


def test_letting_go_of_a_chosen_backup(running):
    app, port, tmp = running
    _, data = download(port)
    upload_id = upload(port, data)[1]["id"]
    resp, body = call(port, "POST", "/api/backup/forget", body={"id": upload_id}, headers=H)
    assert resp.status == 200 and json.loads(body) == {"ok": True}
    assert restore(port, upload_id)[0] == 409


def test_nothing_else_is_chosen_while_one_is_restored(running):
    app, port, tmp = running
    _, data = download(port)
    upload_id = upload(port, data)[1]["id"]
    app.backup_waiting.take(upload_id)  # as a restore does, for as long as it takes
    try:
        status, got = upload(port, data)
        assert status == 409 and "being restored" in got["error"]
        assert restore(port, upload_id)[0] == 409
    finally:
        app.backup_waiting.release(False)
    assert restore(port, upload_id)[0] == 200


def test_odd_values_in_a_backup_are_taken_as_the_player_would(running):
    """A hand-edited backup, say: counted as the player will take it,
    rather than failing to say what's in it."""
    app, port, tmp = running
    odd = {"stations": 5, "music_folders": "x", "alarms": [1], "remote_port": "abc"}
    bundle = kit.to_bytes(app="Station Player", version="1", files={"config.json": json.dumps(odd).encode()})
    status, got = upload(port, bundle)
    assert status == 200, got
    assert got["music"] == 0 and got["alarms"] == 0
    assert restore(port, got["id"])[0] == 200


def test_a_garbled_length_is_turned_away(running):
    app, port, tmp = running
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", "/api/backup/inspect")
    conn.putheader("Host", f"127.0.0.1:{port}")
    conn.putheader("X-Station-Player", "1")
    conn.putheader("Content-Length", "lots")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 400 and json.loads(resp.read())["error"] == "Choose a backup to restore"
    conn.close()
