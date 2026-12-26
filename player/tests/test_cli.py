import pytest
import json
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from conftest import write_itunes_xml, write_wav
from station_player import __main__ as cli


def test_cli_classifies_sources_and_scans_once(tmp_path, monkeypatch):
    exports = tmp_path / "exports"
    write_itunes_xml(exports / "rebirth-radio" / "001.xml", [], [])  # nested, like station-studio
    music = tmp_path / "Music"
    write_wav(music / "a.wav")
    single = write_itunes_xml(tmp_path / "lib.xml", [], [])

    scans = []
    real_load = cli.PlayerApp._rebuild

    def counting(self):
        scans.append(1)
        return real_load(self)

    monkeypatch.setattr(cli.PlayerApp, "_rebuild", counting)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    started = []

    class FakeServer:
        def serve_forever(self):
            started.append(1)
            raise KeyboardInterrupt

        def server_close(self):
            pass

    def fake_make_server(app, port):
        started.append(app)
        return FakeServer()

    monkeypatch.setattr(cli, "make_server", fake_make_server)
    threads = []
    real_bg = cli.PlayerApp.scan_in_background
    monkeypatch.setattr(cli.PlayerApp, "scan_in_background", lambda self, on_done=None: threads.append(real_bg(self, on_done)))

    rc = cli.main([str(exports), str(music), str(single), str(music / "a.wav"),
                   str(tmp_path / "missing"), "--no-browser"])
    assert rc == 0
    for t in threads:
        t.join(5)
    assert len(scans) == 1  # one scan, after the server is up, with every source

    saved = json.loads((tmp_path / "player-home" / "config.json").read_text())
    assert saved["playlist_sources"] == [str(exports.resolve()), str(single.resolve())]
    assert saved["music_folders"] == [str(music.resolve())]


def test_cli_registers_an_itunes_folder_as_both(tmp_path, monkeypatch):
    itunes = tmp_path / "iTunes"
    write_itunes_xml(itunes / "iTunes Library.xml", [], [])
    write_wav(itunes / "iTunes Media" / "Music" / "a.wav")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("stop")))
    cli.main([str(itunes), str(empty), "--no-browser"])
    saved = json.loads((tmp_path / "player-home" / "config.json").read_text())
    assert saved["playlist_sources"] == [str(itunes.resolve())]
    assert saved["music_folders"] == [str(itunes.resolve()), str(empty.resolve())]


def test_cli_hands_sources_to_a_running_copy_instead_of_saving(tmp_path, monkeypatch):
    music = tmp_path / "Music"
    write_wav(music / "a.wav")
    sent, opened = [], []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "_send_sources", lambda url, sources: sent.extend(sources))
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: opened.append(url))
    monkeypatch.setattr(cli, "make_server", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no second server")))
    assert cli.main([str(music)]) == 0
    assert sent == [("music", str(music.resolve()))]
    assert opened == ["http://127.0.0.1:8765/"]
    # The running copy owns the settings file; this one must not write it.
    assert not (tmp_path / "player-home" / "config.json").exists()


def test_running_instance_check_against_a_real_server(tmp_path, monkeypatch):
    # A system proxy with no localhost exception must not hide the copy.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    import threading
    from station_player.config import ConfigStore
    from station_player.server import PlayerApp, make_server
    server = make_server(PlayerApp(ConfigStore()), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        assert cli._running_instance(f"http://127.0.0.1:{port}/")
        cli._send_sources(f"http://127.0.0.1:{port}/", [("music", str(tmp_path))])
        saved = json.loads((tmp_path / "player-home" / "config.json").read_text())
        assert saved["music_folders"] == [str(tmp_path.resolve())]
    finally:
        server.shutdown()
        server.server_close()
    assert not cli._running_instance(f"http://127.0.0.1:{port}/")


def test_cli_shortcut_flags(monkeypatch):
    calls = []

    class FakeDesktop:
        def set_shortcut(self, on):
            calls.append(("shortcut", on))

        def set_login(self, on):
            calls.append(("login", on))

        def remove_all(self):
            calls.append(("remove",))

    monkeypatch.setattr(cli, "Desktop", FakeDesktop)
    assert cli.main(["--add-shortcut", "--start-at-login"]) == 0
    assert cli.main(["--remove-shortcuts"]) == 0
    assert calls == [("shortcut", True), ("login", True), ("remove",)]


def test_app_mode_logs_to_a_file(tmp_path, monkeypatch):
    import logging
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("port busy")))
    root = logging.getLogger()
    saved = root.handlers[:]
    try:
        assert cli.main(["--app", "--no-browser"]) == 1
        for h in root.handlers:
            h.flush()
        log = (tmp_path / "player-home" / "station-player.log").read_text()
        assert "port busy" in log
    finally:
        for h in root.handlers:
            if h not in saved:
                h.close()
        root.handlers[:] = saved


def test_mac_style_launch_detaches_and_reuses_the_running_copy(tmp_path, monkeypatch):
    # Real processes: the first launch starts a detached player and exits;
    # the second finds it running. (macOS needs this; it runs anywhere.)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    opened = []
    started = []  # the detached player: the app lets go of it, the test waits for it
    real_popen = cli.subprocess.Popen
    monkeypatch.setattr(cli.subprocess, "Popen", lambda *a, **k: started.append(real_popen(*a, **k)) or started[-1])
    monkeypatch.setattr(cli, "_detach_needed", lambda: True)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: opened.append(url))
    monkeypatch.setenv("PYTHONPATH", str(Path(cli.__file__).resolve().parents[1]))
    try:
        assert cli.main(["--app", "--port", str(port)]) == 0
        assert opened == [url]
        assert cli._running_instance(url)
        assert cli.main(["--app", "--port", str(port)]) == 0  # second click
        assert opened == [url, url]
    finally:
        quit_req = urllib.request.Request(url + "api/quit", data=b"{}",
                                          headers={"X-Station-Player": "1"}, method="POST")
        try:
            urllib.request.urlopen(quit_req, timeout=5).close()
        except OSError:
            pass
        for proc in started:  # quit, so it ends (and none is left running)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    deadline = time.monotonic() + 5
    while cli._running_instance(url) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not cli._running_instance(url)


def test_app_mode_shows_the_copy_that_won_a_startup_race(monkeypatch):
    answers = iter([False, False, True])
    opened = []
    monkeypatch.setattr(cli, "_running_instance", lambda url: next(answers))
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: opened.append(url))
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    assert cli.main(["--app"]) == 0
    assert opened == ["http://127.0.0.1:8765/"]


def test_scan_problems_are_reported_once_the_scan_finishes(tmp_path, monkeypatch, capsys):
    store_missing = tmp_path / "gone"
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    threads = []
    real_bg = cli.PlayerApp.scan_in_background
    monkeypatch.setattr(cli.PlayerApp, "scan_in_background",
                        lambda self, on_done=None: threads.append(real_bg(self, on_done)))

    class FakeServer:
        def serve_forever(self):
            for t in threads:
                t.join(5)
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(cli, "make_server", lambda app, port: FakeServer())
    home = tmp_path / "player-home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"music_folders": [str(store_missing)]}))
    assert cli.main(["--no-browser"]) == 0
    assert "Music folder not found" in capsys.readouterr().out


def test_audio_files_are_opened_not_added(tmp_path):
    from conftest import write_wav
    song = write_wav(tmp_path / "a song.wav")
    assert cli._classify(str(song)) == [("open", str(song.resolve()))]
    (tmp_path / "notes.txt").write_text("x")
    assert "audio file" in cli._classify(str(tmp_path / "notes.txt"))


def test_open_with_plays_in_the_running_copy(tmp_path, monkeypatch):
    song = write_wav(tmp_path / "song.wav")
    sent, shown = [], []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(url))
    window = {"open": True}
    monkeypatch.setattr(cli, "_send_open", lambda url, files: (sent.append(files), window["open"])[1])
    assert cli.main(["--app", str(song)]) == 0
    assert sent == [[str(song.resolve())]] and shown == []  # its window plays it
    window["open"] = False
    assert cli.main(["--app", str(song)]) == 0
    assert shown == ["http://127.0.0.1:8765/"]  # no window open: open one


def test_send_open_against_a_real_server(tmp_path):
    import threading
    from station_player.config import ConfigStore
    from station_player.server import PlayerApp, make_server
    app = PlayerApp(ConfigStore())
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        song = write_wav(tmp_path / "song.wav")
        assert cli._send_open(f"http://127.0.0.1:{server.server_address[1]}/", [str(song)]) is False
        assert app.open_request["seq"] > 0
    finally:
        server.shutdown()
        server.server_close()


def test_station_icon_plays_in_the_running_copy(monkeypatch):
    sent, shown = [], []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(url))
    window = {"open": True}
    monkeypatch.setattr(cli, "_send_station", lambda url, st: (sent.append(st), window["open"])[1])
    assert cli.main(["--app", "--station", "https://s.example/live"]) == 0
    assert sent == ["https://s.example/live"] and shown == []
    window["open"] = False
    assert cli.main(["--app", "--station", "https://s.example/live"]) == 0
    assert shown == ["http://127.0.0.1:8765/"]


def test_station_icon_starts_the_player_playing(monkeypatch):
    from station_player.config import DEFAULT_STATIONS
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "_detach_needed", lambda: False)
    apps = []

    class FakeServer:
        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(cli, "make_server", lambda app, port: (apps.append(app), FakeServer())[1])
    monkeypatch.setattr(cli.PlayerApp, "scan_in_background", lambda self, on_done=None: None)
    monkeypatch.setattr(cli.PlayerApp, "keep_checking_for_updates", lambda self: None)
    url = DEFAULT_STATIONS[1]["url"]
    assert cli.main(["--no-browser", "--station", url]) == 0
    assert [(c["cmd"], c["hold"]) for c in apps[0].remote_commands] == [("station", True)]


def test_send_station_against_a_real_server(capsys):
    import threading
    from station_player.config import DEFAULT_STATIONS, ConfigStore
    from station_player.server import PlayerApp, make_server
    app = PlayerApp(ConfigStore())
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        assert cli._send_station(base, DEFAULT_STATIONS[0]["url"]) is False  # no window open
        assert len(app.remote_commands) == 1
        assert cli._send_station(base, "https://gone.example/") is False
        assert "isn't one of your stations any more" in capsys.readouterr().err
    finally:
        server.shutdown()
        server.server_close()


def test_station_player_link_starts_without_a_window(monkeypatch):
    shown = []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(url))
    assert cli.main(["station-player://start", "-psn_0_12345"]) == 0
    assert shown == []  # the page that asked is the window


def test_station_player_open_link_shows_the_window(monkeypatch):
    # Studio's and Server's Help open Station Player with station-player://open:
    # as clicking its icon, the copy running shows its window.
    shown = []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "_outdated_instance", lambda url: False)
    monkeypatch.setattr(cli, "_send_sources", lambda url, sources: None)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(url))
    for link in ("station-player://open", "STATION-PLAYER://open/", "station-player:open"):
        assert cli.main([link]) == 0
    assert len(shown) == 3


def test_which_station_player_links_ask_for_the_window():
    from station_player.desktop import link_opens_window
    assert link_opens_window("station-player://open")
    assert link_opens_window("station-player://Open/?from=studio")
    assert not link_opens_window("station-player://start")
    assert not link_opens_window("station-player://")
    assert not link_opens_window("station-player://opener")


def test_bundled_app_always_runs_as_an_app(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "bundled", lambda: True)
    monkeypatch.setattr(cli, "_log_to_file", lambda: seen.append("log"))
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: seen.append("show"))
    assert cli.main([]) == 0
    assert seen == ["log", "show"]


def test_mac_app_always_hands_over_to_its_helper(monkeypatch, tmp_path):
    started, shown = [], []
    monkeypatch.setattr(cli, "bundled", lambda: True)
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    monkeypatch.setattr(cli, "app_executable", lambda: tmp_path / "station-player-server")
    monkeypatch.setattr(cli, "_log_to_file", lambda: None)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "_start_detached", lambda *a: (started.append(a), True)[1])
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(url))
    monkeypatch.setattr(cli, "make_server", lambda app, port: pytest.fail("the app itself must not serve"))
    windows = []
    monkeypatch.setattr(cli, "_own_mac_window", lambda url: windows.append(url) or 0)
    # A station-player: link (no window) and a click in the Finder (the app's own window).
    assert cli.main(["station-player://start"]) == 0
    assert cli.main([]) == 0
    assert len(started) == 2 and windows == ["http://127.0.0.1:8765/"] and shown == []


def _mac_app(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "bundled", lambda: True)
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    monkeypatch.setattr(cli, "app_executable", lambda: tmp_path / "station-player-server")
    monkeypatch.setattr(cli, "_log_to_file", lambda: None)
    monkeypatch.setattr(cli, "_outdated_instance", lambda url: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: pytest.fail("the app itself must not serve"))
    monkeypatch.setattr(cli, "_offer_move", lambda url: False)  # in Applications


def test_mac_app_moving_to_applications_leaves_it_to_the_moved_one(monkeypatch, tmp_path):
    _mac_app(monkeypatch, tmp_path)
    offered = []
    monkeypatch.setattr(cli, "_offer_move", lambda url: offered.append(url) or True)
    monkeypatch.setattr(cli, "_running_instance", lambda url: pytest.fail("it's moving"))
    monkeypatch.setattr(cli, "_own_mac_window", lambda url: pytest.fail("it's moving"))
    assert cli.main([]) == 0
    assert offered == ["http://127.0.0.1:8765/"]
    # Started without a window (a station-player: link): nobody to ask.
    offered.clear()
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "_send_sources", lambda url, sources: None)
    assert cli.main(["station-player://start"]) == 0
    assert offered == []


def test_the_move_offer_stops_a_copy_running_without_its_window(monkeypatch):
    from station_appkit import macmove

    from station_player.appinfo import APP
    got = {}
    monkeypatch.setattr(cli, "mac_app_bundle", lambda: Path("/Volumes/Station Player/Station Player.app"))
    monkeypatch.setattr(macmove, "offer", lambda app, bundle, quit_running: got.update(
        app=app, bundle=bundle, quit_running=quit_running) or True)
    assert cli._offer_move("http://127.0.0.1:8765/") is True
    assert got["app"] == APP and got["bundle"] == Path("/Volumes/Station Player/Station Player.app")
    quits = []
    monkeypatch.setattr(cli, "_quit_instance", lambda url: quits.append(url) or True)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    got["quit_running"]()
    assert quits == []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    got["quit_running"]()
    assert quits == ["http://127.0.0.1:8765/"]


def test_mac_app_window_hands_files_and_stations_to_the_running_player(monkeypatch, tmp_path):
    _mac_app(monkeypatch, tmp_path)
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    sent, windows = [], []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "_start_detached", lambda *a: pytest.fail("one is running already"))
    monkeypatch.setattr(cli, "_send_open", lambda url, files: sent.append(("open", files)) or True)
    monkeypatch.setattr(cli, "_send_station", lambda url, station: sent.append(("station", station)) or True)
    monkeypatch.setattr(cli, "_own_mac_window", lambda url: windows.append(url) or 0)
    assert cli.main([str(song), "--station", "https://radio.example/live"]) == 0
    assert sent == [("open", [str(song)]), ("station", "https://radio.example/live")]
    assert windows == ["http://127.0.0.1:8765/"]  # shown even though a page was open to play them


def test_mac_app_without_its_own_window_opens_a_tab(monkeypatch, tmp_path):
    from station_player.config import ConfigStore
    store = ConfigStore()
    store.config.own_window = False
    store.save()
    _mac_app(monkeypatch, tmp_path)
    shown = []
    monkeypatch.setattr(cli, "_running_instance", lambda url: True)
    monkeypatch.setattr(cli, "_own_mac_window", lambda url: pytest.fail("the setting is off"))
    monkeypatch.setattr(cli, "open_ui", lambda url, home, own_window=True: shown.append(own_window))
    assert cli.main([]) == 0
    assert shown == [False]


def test_files_dropped_on_the_open_mac_app_are_played_or_added(monkeypatch, tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    music = tmp_path / "Music"
    music.mkdir()
    write_wav(music / "a.wav")
    added, opened = [], []
    monkeypatch.setattr(cli, "_send_sources", lambda url, sources: added.extend(sources))
    monkeypatch.setattr(cli, "_send_open", lambda url, files: opened.extend(files) or True)
    cli._open_with("http://127.0.0.1:8765/", [str(song), str(music), str(tmp_path / "gone.mp3")])
    assert opened == [str(song)]
    assert ("music", str(music)) in added


def test_an_older_copy_makes_way_for_this_one(monkeypatch):
    # Left running at login by a pipx install, or by the version before an update.
    answers = iter([True, False])
    asked = []
    monkeypatch.setattr(cli, "_running_instance", lambda url: next(answers))
    monkeypatch.setattr(cli, "_outdated_instance", lambda url: True)
    monkeypatch.setattr(cli, "_quit_instance", lambda url: asked.append(url) or True)
    monkeypatch.setattr(cli, "_send_open", lambda url, files: pytest.fail("handed over to the old copy"))
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("stop here")))
    assert cli.main(["--no-browser"]) == 1  # went on to start its own
    assert asked == ["http://127.0.0.1:8765/"]


def test_outdated_instance_compares_versions_and_kind(monkeypatch):
    import io
    import json as _json
    state = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli._local, "open", lambda url, timeout=0: Resp(_json.dumps(state).encode()))
    url = "http://127.0.0.1:8765/"
    state.update(version=cli.__version__, bundled=False)
    assert not cli._outdated_instance(url)
    state.update(version="0.1.0")
    assert cli._outdated_instance(url)
    state.update(version="99.0.0")
    assert not cli._outdated_instance(url)  # a newer copy keeps running
    monkeypatch.setattr(cli, "bundled", lambda: True)
    assert cli._outdated_instance(url)  # the downloaded app replaces a pipx copy
    state.update(bundled=True)
    assert not cli._outdated_instance(url)


def test_send_station_closes_the_players_error(monkeypatch, capsys):
    """An HTTP error is a response too: the reason is read from it, then
    it's closed rather than left to the garbage collector."""
    import io
    import urllib.error

    bodies, kept = [], []  # kept: so only an explicit close() can close it

    def refuse(req, timeout=None):
        bodies.append(io.BytesIO(b'{"error": "No such station"}'))
        kept.append(urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, bodies[-1]))
        raise kept[-1]

    monkeypatch.setattr(cli._local, "open", refuse)
    assert not cli._send_station("http://127.0.0.1:1/", "http://radio.example/stream")
    assert "No such station" in capsys.readouterr().err
    assert len(bodies) == 1 and bodies[0].closed


def test_the_mac_window_opens_in_the_appearance_last_saved(tmp_path):
    assert cli._saved_appearance(tmp_path) is None  # no settings yet: theme.js's default
    (tmp_path / "config.json").write_text(json.dumps({"prefs": {"appearance": "light"}}))
    assert cli._saved_appearance(tmp_path) == "light"
    for junk in ('{"prefs": {"appearance": "neon"}}', '{"prefs": []}', '[]', "not json", '{"prefs": {}}'):
        (tmp_path / "config.json").write_text(junk)
        assert cli._saved_appearance(tmp_path) is None, junk


# ---------- when it can't start, it says why (item 37) ----------


@pytest.fixture
def dialogs(monkeypatch):
    """What the downloaded app's "couldn't start" dialogs said."""
    from station_appkit import startfail
    shown = []
    monkeypatch.setattr(startfail, "_dialog", lambda title, detail: shown.append((title, detail)))
    return shown


class _StoppedHelper:
    def poll(self):
        return 1


def test_the_opened_app_says_why_its_helper_stopped_at_once(monkeypatch, tmp_path, dialogs):
    """The helper (the Mac app's, or on Windows the one a shortcut starts)
    notes why it stopped; the app that started it says so straight away."""
    home = tmp_path / "player-home"
    home.mkdir()
    monkeypatch.setattr(cli.sys, "frozen", True, raising=False)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)

    def popen(cmd, **kw):
        from station_appkit import startfail
        assert kw["env"][cli._CHILD_ENV] == "1" and kw["env"][startfail.WAITED_ON] == "1"
        startfail.note(home, "Something else is using port 8765, which Station Player needs.")
        return _StoppedHelper()

    monkeypatch.setattr(cli.subprocess, "Popen", popen)
    started = time.monotonic()
    assert cli._start_detached(8765, [], "http://127.0.0.1:8765/") is False
    assert time.monotonic() - started < 5
    assert dialogs == [("Station Player couldn't start",
                        "Something else is using port 8765, which Station Player needs.\n\n"
                        f"More in its log: {home / 'station-player.log'}")]


def test_a_helper_whose_port_is_taken_leaves_why_for_its_opener(monkeypatch, tmp_path, dialogs):
    from station_appkit import startfail
    monkeypatch.setattr(cli.sys, "frozen", True, raising=False)
    monkeypatch.setenv(cli._CHILD_ENV, "1")
    monkeypatch.setattr(startfail, "_waited_on", True)  # its opener waits
    monkeypatch.setattr(cli, "_log_to_file", lambda: None)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "_wait_for_instance", lambda url, s: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    assert cli.main(["--app", "--no-browser"]) == 1
    assert dialogs == []
    assert "port 8765" in (tmp_path / "player-home" / "start-failed.txt").read_text()


def test_a_helper_nobody_waits_for_says_why_itself(monkeypatch, tmp_path, dialogs):
    """Started by Update now (or at login), with nobody waiting for it, a
    helper says why it couldn't start: a note would go unread."""
    from station_appkit import startfail
    monkeypatch.setattr(cli.sys, "frozen", True, raising=False)
    monkeypatch.setenv(cli._CHILD_ENV, "1")
    monkeypatch.setattr(startfail, "_waited_on", False)
    monkeypatch.setattr(cli, "_log_to_file", lambda: None)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "_wait_for_instance", lambda url, s: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    assert cli.main(["--app", "--no-browser"]) == 1
    assert dialogs[0][1].startswith("Something else is using port 8765, which Station Player needs (in use).")
    assert not (tmp_path / "player-home" / "start-failed.txt").exists()


def test_the_app_says_when_its_port_is_taken(monkeypatch, tmp_path, dialogs):
    """Run in its own process (on Windows, started with no window), the
    app says so itself."""
    monkeypatch.setattr(cli.sys, "frozen", True, raising=False)
    monkeypatch.delenv(cli._CHILD_ENV, raising=False)
    monkeypatch.setattr(cli, "_log_to_file", lambda: None)
    monkeypatch.setattr(cli, "_running_instance", lambda url: False)
    monkeypatch.setattr(cli, "_wait_for_instance", lambda url, s: False)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    assert cli.main(["--no-browser"]) == 1
    assert dialogs[0][1].startswith("Something else is using port 8765, which Station Player needs (in use).")


def test_anything_unexpected_at_start_is_said_in_the_app_and_raised_in_a_terminal(monkeypatch, dialogs):
    def broken(argv):
        raise ValueError("bad state")

    monkeypatch.setattr(cli, "_main", broken)
    monkeypatch.setattr(cli.sys, "frozen", False, raising=False)
    with pytest.raises(ValueError):
        cli.main([])
    assert dialogs == []
    monkeypatch.setattr(cli.sys, "frozen", True, raising=False)
    assert cli.main([]) == 1
    assert dialogs[0][1].startswith("Something went wrong as it started: bad state")
