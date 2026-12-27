import json
import os
import re
import time

import pytest

from station_server.config import ConfigStore, clean_station, newest_week


def test_clean_station_checks_fields():
    st = clean_station({"name": "  Rebirth  ", "server": "shoutcast://1.2.3.4:8000", "bitrate": "128",
                        "remaps": [{"from": "/a", "to": "/b"}, {"from": "", "to": "x"}],
                        "start_mode": "odd", "week_start": {"day": 12}})
    assert st.name == "Rebirth" and st.bitrate == 128 and st.id
    assert st.remaps == [{"from": "/a", "to": "/b"}]
    assert st.start_mode == "clock" and st.week_start == {"day": 0, "time": "00:00"}
    with pytest.raises(ValueError, match="between 32 and 320"):
        clean_station({"bitrate": 1000})
    with pytest.raises(ValueError, match="shoutcast://"):
        clean_station({"server": "http://x:8000"})


def test_blank_password_keeps_the_saved_one():
    old = clean_station({"password": "secret"})
    new = clean_station({"password": "", "name": "Renamed"}, old)
    assert new.password == "secret" and new.id == old.id and new.name == "Renamed"
    shown = new.to_json(secrets=False)
    assert shown["password"] == "" and shown["has_password"] is True


def test_store_round_trip_is_private(tmp_path):
    store = ConfigStore(tmp_path)
    store.config.stations.append(clean_station({"name": "A", "password": "pw"}))
    store.save()
    if os.name == "posix":
        assert (tmp_path / "config.json").stat().st_mode & 0o777 == 0o600
    again = ConfigStore(tmp_path)
    assert again.config.stations[0].name == "A" and again.config.stations[0].password == "pw"


def test_broken_settings_are_kept_aside(tmp_path):
    (tmp_path / "config.json").write_text("{nope")
    store = ConfigStore(tmp_path)
    assert store.config.stations == [] and store.warnings
    assert list(tmp_path.glob("config.broken-*.json"))


def test_newest_week(tmp_path):
    assert newest_week(tmp_path) is None
    for name in ("011.xml", "012.xml", "013-v2.xml", "009.xml"):
        (tmp_path / name).write_text("x")
    assert newest_week(tmp_path).name == "012.xml"
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.xml").write_text("x")
    time.sleep(0.01)
    (other / "b.xml").write_text("x")
    os.utime(other / "a.xml", (1, 1))
    assert newest_week(other).name == "b.xml"


def test_a_password_written_into_an_address_stays_on_this_computer():
    """icecast://source:secret@host works with the password field blank:
    the page and phone access are shown the address without it, and it's
    kept when the page saves the same address back (it rebuilds it from
    its parts, without one)."""
    from station_server.config import Station, address_password, without_password
    st = clean_station({"name": "Rebirth", "server": "icecast://source:s3cret@stream.example.com:8000/live",
                        "also_server": "shoutcast://:also%40pw@other.example.com:8010", "also_password": ""},
                       passwords_needed=False)
    shown = st.to_json(secrets=False)
    assert "s3cret" not in str(shown) and "also" + "%40pw" not in str(shown)
    assert shown["server"] == "icecast://source@stream.example.com:8000/live" and shown["has_password"]
    assert shown["also_server"] == "shoutcast://other.example.com:8010" and shown["has_also_password"]
    assert st.to_json()["server"] == "icecast://source:s3cret@stream.example.com:8000/live"  # (config.json: kept)
    saved = clean_station({"server": shown["server"], "also_server": shown["also_server"], "genre": "House"}, st)
    assert saved.server == st.server and saved.also_server == st.also_server and saved.genre == "House"
    moved = clean_station({"server": "icecast://source@elsewhere.example.com:8000/live"}, st)
    assert moved.server == "icecast://source@elsewhere.example.com:8000/live"  # not for another server
    assert address_password(st.also_server) == "also@pw" and without_password("shoutcast://h:1") == "shoutcast://h:1"
    assert not Station(server="icecast://h:1/x").to_json(secrets=False)["has_password"]


# ---------- a server's address is checked as it's saved ----------


@pytest.mark.parametrize("field, value, said", [
    ("server", "shoutcast://radio.example.com:99999", "The server's port is a number from 1 to 65534"),
    ("server", "shoutcast://radio.example.com:65535", "The server's port is a number from 1 to 65534"),  # its source is on 65536
    ("server", "icecast://radio.example.com:0/classics", "The server's port is a number from 1 to 65535"),
    ("server", "icecast://radio.example.com:abc/classics", "The server's port is a number from 1 to 65535"),
    ("server", "icecast://radio.example.com/classics", "The server's port is a number from 1 to 65535"),
    ("server", "icecast://:8000/classics", "The server's address is missing"),
    ("test_server", "icecast://radio.example.com:70000/test", "The test server's port"),
    ("also_server", "shoutcast://other.example.com:99999", "The second server's port"),
])
def test_a_server_that_cant_be_sent_to_isnt_saved(field, value, said):
    data = {"name": "Rebirth Classics", "server": "icecast://radio.example.com:8000/classics", "also_password": "x",
            field: value}
    with pytest.raises(ValueError, match=re.escape(said)):
        clean_station(data)


def test_a_server_that_can_be_sent_to_is_saved():
    st = clean_station({"name": "Rebirth Classics", "server": "shoutcast://radio.example.com:65534",
                        "test_server": "icecast://radio.example.com:8000/test",
                        "also_server": "icecast://source@other.example.com:1/x", "also_password": "hackme"})
    assert st.server == "shoutcast://radio.example.com:65534" and st.also_server.endswith(":1/x")


def test_one_saved_before_the_check_is_kept_from_the_settings_file(tmp_path):
    """Left out, it would be gone: kept, it says what's wrong going on air."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"stations": [
        {"id": "abc123", "name": "Rebirth Classics", "server": "shoutcast://radio.example.com:99999"}]}))
    store = ConfigStore(home)
    assert [s.server for s in store.config.stations] == ["shoutcast://radio.example.com:99999"]
    assert not store.warnings
