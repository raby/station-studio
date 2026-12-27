"""Where a station's weeks and music come from (sources.py), on the station's
page: the weeks Station Studio sends or an exports folder, the weeks it
has, and where its songs are found (item 45)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from conftest import station_export, write_wav
from station_server import pagescript
from station_server.playlist import load_queue
from station_server.sources import music_places, shown, weeks_source
from test_app import api, exports  # noqa: F401 (fixtures)


def page_script() -> str:
    """The page's script as the browser gets it: static/js/'s parts joined."""
    return pagescript.PAGE.script().decode("utf-8")


def P(text: str) -> str:
    """A path as this computer writes it (\\ on Windows)."""
    return str(Path(text))


# ---------- where the songs are found ----------


def test_songs_in_one_folder_of_music_name_that_folder():
    got = music_places([Path("/Volumes/Music/Rebirth/A/One/1.mp3"), Path("/Volumes/Music/Rebirth/B/Two/2.mp3"),
                        None])  # None: a song not found
    assert got == {"places": [{"folder": P("/Volumes/Music/Rebirth"), "count": 2}], "more": 0}


def test_songs_spread_wider_name_the_biggest_places_and_count_the_rest():
    paths = ([Path(f"/Volumes/Music/Rebirth/{i}.mp3") for i in range(5)]
             + [Path(f"/Users/rob/Music/Old/{i}.mp3") for i in range(3)]
             + [Path("/srv/a/x/1.mp3"), Path("/opt/b/y/2.mp3")])
    got = music_places(paths)
    assert [p["folder"] for p in got["places"]] == [P("/Volumes/Music/Rebirth"), P("/Users/rob/Music/Old"),
                                                         P("/srv/a/x")]
    assert [p["count"] for p in got["places"]] == [5, 3, 1] and got["more"] == 1


def test_one_library_with_a_folder_per_artist_is_one_place():
    # D:\\Music\\<artist>\\<album> on Windows: the library, not each artist.
    paths = [Path(f"/Music/Artist {i}/Album/{i}.mp3") for i in range(50)]
    assert music_places(paths)["places"] == [{"folder": P("/Music"), "count": 50}]


def test_two_drives_or_two_folders_at_home_are_told_apart(monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/Users/rob")))
    got = music_places([Path("/Volumes/Music/Rebirth/A/1.mp3"), Path("/Volumes/Music/Rebirth/B/2.mp3"),
                        Path("/Volumes/Spare/Old/3.mp3"), Path("/Users/rob/Music/Mine/4.mp3"),
                        Path("/Users/rob/Downloads/5.mp3")])
    assert got["places"] == [{"folder": P("/Volumes/Music/Rebirth"), "count": 2}, {"folder": P("/Volumes/Spare/Old"), "count": 1},
                             {"folder": str(Path("~") / "Music" / "Mine"), "count": 1}]
    assert got["more"] == 1
    # One folder at home is named, rather than home itself.
    assert music_places([Path("/Users/rob/Music/a/1.mp3"), Path("/Users/rob/Music/b/2.mp3")])["places"] == [
        {"folder": str(Path("~") / "Music"), "count": 2}]


def test_no_songs_found_says_nothing_and_home_is_shown_as_tilde():
    assert music_places([None, None]) is None and music_places([]) is None
    assert shown(Path.home() / "Music" / "Rebirth") == str(Path("~") / "Music" / "Rebirth")
    assert shown(Path("/Volumes/Music")) == P("/Volumes/Music")


# ---------- where the weeks come from ----------


def weeks_folder(tmp_path: Path, numbers) -> Path:
    folder = tmp_path / "weeks" / "abc"
    folder.mkdir(parents=True)
    for n in numbers:
        (folder / f"{n:03d}.xml").write_text("<plist/>")
    (folder / "012-v2.xml").write_text("<plist/>")  # an archived version: not a week
    return folder


def test_the_weeks_it_has_from_now_with_when_the_next_goes_on(tmp_path):
    folder = weeks_folder(tmp_path, [10, 11, 12, 13, 14])
    at = datetime(2026, 12, 28).astimezone()
    got = weeks_source(str(folder), tmp_path / "elsewhere", folder / "012.xml", (folder / "013.xml", at))
    assert got == {"kind": "exports", "where": shown(folder), "weeks": [
        {"week": 12, "now": True}, {"week": 13, "now": False, "at": at.isoformat(timespec="minutes")},
        {"week": 14, "now": False}]}


def test_a_week_playing_from_another_folder_isnt_this_folders(tmp_path):
    # Edit › Station chose another folder while on air: that applies next time.
    folder = weeks_folder(tmp_path, [12, 13])
    other = tmp_path / "before"
    at = datetime(2026, 12, 28).astimezone()
    got = weeks_source(str(folder), None, other / "012.xml", (other / "013.xml", at))
    assert got["weeks"] == [{"week": 12, "now": False}, {"week": 13, "now": False}]


def test_weeks_kept_in_station_servers_own_folder_are_station_studios(tmp_path):
    folder = weeks_folder(tmp_path, [13])
    got = weeks_source(str(folder), tmp_path / "weeks", folder / "013.xml", None)
    assert got["kind"] == "studio" and got["weeks"] == [{"week": 13, "now": True}]
    assert weeks_source(str(weeks_folder(tmp_path / "b", [])), tmp_path / "b" / "weeks", None, None)["weeks"] == []


def test_one_playlist_a_missing_one_or_none(tmp_path):
    xml = tmp_path / "week.xml"
    xml.write_text("<plist/>")
    assert weeks_source(str(xml), None, xml, None) == {"kind": "file", "where": shown(xml)}
    assert weeks_source(str(tmp_path / "gone"), None, None, None) == {"kind": "missing", "where": shown(tmp_path / "gone")}
    assert weeks_source("  ", None, None, None) == {"kind": "none"}


# ---------- on the station's page (/api/state) ----------


def source_of(api, sid):  # noqa: F811
    return next(s for s in api("/api/state")[1]["stations"] if s["station"]["id"] == sid)["source"]


def test_an_off_air_station_lists_its_weeks_without_moving_them_on(api, exports):  # noqa: F811
    sid = api("/api/stations", {"name": "Rebirth Classics", "playlist": str(exports)})[1]["id"]
    got = source_of(api, sid)
    assert got["kind"] == "exports" and got["where"] == shown(exports)
    assert got["weeks"] == [{"week": 12, "now": True}]
    assert "music" not in got  # not known until the playlist is read
    assert not (api.app.store.home / "weeks.json").exists()  # nothing remembered by looking
    state = api("/api/state")[1]
    assert state["weeks_folder"] == shown(api.app.store.home / "weeks")


def test_the_weeks_station_studio_sent_and_where_their_music_is(api, tmp_path):  # noqa: F811
    sid = api("/api/stations", {"name": "Rebirth Radio"})[1]["id"]
    folder = api.app.store.home / "weeks" / sid
    folder.mkdir(parents=True)
    songs = [write_wav(tmp_path / "music" / "Rebirth" / f"Album {i}" / f"{i}.wav", seconds=0.5) for i in range(3)]
    station_export(tmp_path, songs).replace(folder / "013.xml")
    assert api(f"/api/stations/{sid}", {"name": "Rebirth Radio", "playlist": str(folder)})[0] == 200
    runner = api.app.runners[sid]
    runner.queue = load_queue(folder / "013.xml")  # as when it's on air
    got = source_of(api, sid)
    assert got["kind"] == "studio" and got["weeks"] == [{"week": 13, "now": True}]
    assert got["music"]["places"] == [{"folder": shown(tmp_path / "music" / "Rebirth"), "count": 3}]
    first = runner._places
    source_of(api, sid)
    assert runner._places is first  # worked out once for each playlist loaded


def test_on_air_its_the_week_playing_and_the_folder_isnt_looked_at_every_poll(api, exports, monkeypatch):  # noqa: F811
    month_ago = time.time() - 30 * 86400
    for name in ("011.xml", "012.xml"):  # exported weeks ago, as they would be
        os.utime(exports / name, (month_ago, month_ago))
    sid = api("/api/stations", {"name": "Rebirth Classics", "playlist": str(exports)})[1]["id"]
    runner = api.app.runners[sid]
    looked = []
    real = runner._look_at_source
    monkeypatch.setattr(runner, "_look_at_source", lambda on: looked.append(on) or real(on))
    runner._source = None  # as for a new look (saving the station showed it already)
    assert [w["week"] for w in source_of(api, sid)["weeks"] if w["now"]] == [12]
    shutil.copy(exports / "012.xml", exports / "013.xml")
    assert [w["week"] for w in source_of(api, sid)["weeks"]] == [12]  # a few seconds old: not looked again
    assert looked == [False]
    # Going on air (here, with week 11 playing) changes what it depends on: looked at at once.
    runner.state, runner.xml = "on", exports / "011.xml"
    try:
        got = source_of(api, sid)
    finally:
        runner.state, runner.xml = "off", None
    assert looked == [False, True]
    assert [(w["week"], w["now"]) for w in got["weeks"]] == [(11, True), (12, False), (13, False)]
    # And after a few seconds, off air again, the new week is seen.
    monkeypatch.setattr(runner, "SOURCE_FRESH", 0.0)
    got = source_of(api, sid)["weeks"]
    assert [(w["week"], w["now"], "at" in w) for w in got] == [(12, True, False), (13, False, True)]


# ---------- the line on the page (static/js/, sourceFacts) ----------


DOM = """
class Node {
  constructor(name) { this.name = name; this.kids = []; this.attrs = {}; }
  append(c) { this.kids.push(c); } setAttribute(k, v) { this.attrs[k] = v; } addEventListener() {}
  get text() { return this.name === "#text" ? this.value : this.kids.map((k) => k.text).join(""); }
}
const document = { createElement: (t) => new Node(t), createTextNode: (v) => { const n = new Node("#text"); n.value = v; return n; } };
const dayTime = (iso) => `[${iso}]`;
const facts = (src) => { const n = sourceFacts(src); return n && n.kids.map((k) => ({ text: k.text, cls: k.className || "", title: k.attrs.title })); };
"""


def page(steps: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    src = page_script()
    parts = [re.search(rf"^function {name}\(.*?^}}\n", src, re.S | re.M).group(0) for name in ("el", "sourceFacts")]
    return json.loads(subprocess.run([node, "-e", DOM + "".join(parts) + steps], capture_output=True, text=True,
                                     encoding="utf-8", check=True).stdout)


def test_the_page_says_where_the_weeks_and_music_come_from():
    got = page("""console.log(JSON.stringify(facts({kind: "studio", where: "~/.station-server/weeks/abc",
      weeks: [{week: 12, now: true}, {week: 13, now: false, at: "2026-12-28T00:00"}, {week: 14, now: false}],
      music: {places: [{folder: "/Volumes/Music/Rebirth", count: 400}, {folder: "~/Music", count: 20}], more: 1}})));""")
    assert [f["text"] for f in got] == ["Plays the weeks Station Studio sends", "Week 12 now",
                                        "Week 13 from [2026-12-28T00:00]", "Week 14",
                                        "Its music is in /Volumes/Music/Rebirth, ~/Music and 1 more place"]
    assert got[0]["title"] == "Kept in ~/.station-server/weeks/abc" and got[1]["cls"] == "ok"
    assert got[4]["title"] == "/Volumes/Music/Rebirth (400 songs)\n~/Music (20 songs)"


def test_the_page_says_when_theres_nothing_after_this_week_or_no_weeks_at_all():
    got = page("""console.log(JSON.stringify([
      facts({kind: "exports", where: "~/x", weeks: [{week: 12, now: true}],
             music: {places: [{folder: "~/Music", count: 1}], more: 0}}),
      facts({kind: "studio", where: "~/w", weeks: []}),
      facts({kind: "exports", where: "~/x", weeks: []}),
      facts({kind: "file", where: "~/week.xml"}),
      facts({kind: "missing", where: "/Volumes/Gone/x"}),
      facts(null),
      facts({kind: "none"}),
      facts({kind: "file", where: "~/w.xml", music: {places: [{folder: "/a", count: 2}, {folder: "/b", count: 1}], more: 0}})]));""")
    assert [f["text"] for f in got[0]] == ["Plays the weeks in ~/x", "Week 12 now",
                                           "Nothing after week 12 yet: it plays again next week", "Its music is in ~/Music"]
    assert got[0][2]["cls"] == "warn"
    assert [f["text"] for f in got[1]] == ["Plays the weeks Station Studio sends", "None sent yet"]
    assert [f["text"] for f in got[2]] == ["Plays the weeks in ~/x", "No weeks there yet"]
    assert [f["text"] for f in got[3]] == ["Plays one playlist: ~/week.xml"]
    assert got[4][0]["text"] == ("Its playlist isn't there: /Volumes/Gone/x. If it's on a drive or network share, "
                                 "connect that; otherwise choose it again in Edit › Station.")
    assert got[5] is None
    assert got[6] == [{"text": "No playlist yet: let Station Studio send the weeks (Settings › Station Studio), "
                               "or choose its exports folder in Edit › Station", "cls": ""}]
    assert got[7][1]["text"] == "Its music is in /a and /b"
