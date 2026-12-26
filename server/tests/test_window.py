"""The window: the Mac app's own, else a browser's."""
import sys
from pathlib import Path

import pytest

from station_server import __main__ as cli
from station_server.window import download_name, free_path, mac_app_bundle, open_ui

APP = "/Applications/Station Server.app"


def test_only_the_downloaded_mac_app_has_a_window_of_its_own():
    exe = f"{APP}/Contents/MacOS/Station Server"
    assert mac_app_bundle("darwin", exe, True) == Path(APP)
    assert mac_app_bundle("darwin", exe, False) is None  # pip install
    assert mac_app_bundle("win32", exe, True) is None
    assert mac_app_bundle("darwin", "/usr/local/bin/python3", True) is None


def test_open_ui_opens_the_mac_app(tmp_path):
    ran = []
    how = open_ui("http://127.0.0.1:8770/", tmp_path, True, exe="", run=lambda cmd: ran.append(cmd),
                  bundle=tmp_path / "Station Server.app")
    assert how == "window"
    assert ran == [["/usr/bin/open", str(tmp_path / "Station Server.app")]]


def test_downloads_keep_their_name_and_never_overwrite(tmp_path):
    assert download_name('attachment; filename="Rebirth play log.csv"', "http://x/a.csv") == "Rebirth play log.csv"
    assert download_name("attachment; filename*=UTF-8''Caf%C3%A9.csv", "http://x/a.csv") == "Café.csv"
    assert download_name('attachment; filename="../../evil.csv"', "http://x/a") == "evil.csv"
    assert download_name(None, "http://x/api/stations/a/playlog.csv?from=1") == "playlog.csv"
    (tmp_path / "log.csv").write_text("")
    assert free_path(tmp_path, "log.csv").name == "log 2.csv"


def _mac_app(monkeypatch, tmp_path, open_window=True):
    """Pretend to be the downloaded Mac app (not its helper)."""
    from station_server import desktop
    from station_server.config import ConfigStore
    store = ConfigStore(tmp_path / "home")
    store.config.open_window = open_window
    store.save()
    monkeypatch.setenv("STATION_SERVER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "app_executable", lambda: tmp_path / "station-server-helper")
    monkeypatch.setattr(cli, "_log_to_file", lambda home: None)
    monkeypatch.setattr(cli, "_hand_over", lambda port, url, home: 0)
    monkeypatch.setattr(cli, "_offer_move", lambda port, url: False)  # in Applications
    shown, tabs = [], []
    monkeypatch.setattr(cli, "_own_mac_window", lambda url: shown.append(url) or 0)
    import station_server.window as window
    monkeypatch.setattr(window, "open_ui", lambda url, home, own=True, **kw: tabs.append((url, own)) or "tab")
    return shown, tabs


def test_mac_app_moving_to_applications_leaves_it_to_the_moved_one(monkeypatch, tmp_path):
    shown, tabs = _mac_app(monkeypatch, tmp_path)
    offered = []
    monkeypatch.setattr(cli, "_offer_move", lambda port, url: offered.append(url) or True)
    monkeypatch.setattr(cli, "_hand_over", lambda port, url, home: pytest.fail("it's moving"))
    assert cli.main(["app", "--port", "8799"]) == 0
    assert offered == ["http://127.0.0.1:8799/"] and shown == [] and tabs == []
    # Started at login (no window): nobody to ask.
    offered.clear()
    monkeypatch.setattr(cli, "_hand_over", lambda port, url, home: 0)
    assert cli.main(["app", "--no-window", "--port", "8799"]) == 0
    assert offered == []


def test_the_move_offer_stops_a_copy_running_without_its_window(monkeypatch):
    from station_appkit import macmove

    import station_server.window as window
    from station_server.appinfo import APP
    got = {}
    monkeypatch.setattr(window, "mac_app_bundle", lambda: Path("/Volumes/Station Server/Station Server.app"))
    monkeypatch.setattr(macmove, "offer", lambda app, bundle, quit_running: got.update(
        app=app, bundle=bundle, quit_running=quit_running) or True)
    assert cli._offer_move(8799, "http://127.0.0.1:8799/") is True
    assert got["app"] == APP and got["bundle"] == Path("/Volumes/Station Server/Station Server.app")
    running, quits = [False], []
    monkeypatch.setattr(cli, "_running", lambda port: running[0])
    monkeypatch.setattr(cli, "_quit_server", lambda url: quits.append(url) or running.__setitem__(0, False))
    got["quit_running"]()
    assert quits == []
    running[0] = True
    got["quit_running"]()
    assert quits == ["http://127.0.0.1:8799/"]


def test_mac_app_is_station_servers_own_window(monkeypatch, tmp_path):
    shown, tabs = _mac_app(monkeypatch, tmp_path)
    assert cli.main(["app", "--port", "8799"]) == 0
    assert shown == ["http://127.0.0.1:8799/"] and tabs == []


def test_mac_app_with_its_window_off_opens_a_browser_tab(monkeypatch, tmp_path):
    shown, tabs = _mac_app(monkeypatch, tmp_path, open_window=False)
    assert cli.main(["app", "--port", "8799"]) == 0
    assert shown == [] and tabs == [("http://127.0.0.1:8799/", False)]


def test_mac_app_started_at_login_shows_nothing(monkeypatch, tmp_path):
    shown, tabs = _mac_app(monkeypatch, tmp_path)
    assert cli.main(["station-server://start"]) == 0
    assert shown == [] and tabs == []


def test_an_older_copy_running_makes_way(monkeypatch):
    states = [{"version": "0.4.0", "stations": []}]
    quits = []
    monkeypatch.setattr(cli, "_running_state", lambda port: states[0] if states else None)
    monkeypatch.setattr(cli, "_quit_server", lambda url: quits.append(url) or states.clear())
    cli._replace_older(8770, "http://127.0.0.1:8770/")
    assert quits == ["http://127.0.0.1:8770/"]


def test_the_same_or_a_newer_copy_is_left_alone(monkeypatch):
    quits = []
    monkeypatch.setattr(cli, "_quit_server", lambda url: quits.append(url))
    for version in (cli.__version__, "99.0.0"):
        monkeypatch.setattr(cli, "_running_state", lambda port, v=version: {"version": v, "stations": []})
        cli._replace_older(8770, "http://127.0.0.1:8770/")
    assert quits == []


def test_the_mac_window_opens_in_the_appearance_last_saved(tmp_path):
    assert cli._saved_appearance(tmp_path) is None  # no settings yet: theme.js's default
    (tmp_path / "config.json").write_text('{"appearance": "system"}')
    assert cli._saved_appearance(tmp_path) == "system"
    for junk in ('{"appearance": "neon"}', '[]', "not json", "{}"):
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


def test_the_mac_app_says_why_its_helper_stopped_at_once(monkeypatch, tmp_path, dialogs):
    import subprocess
    import time
    from station_appkit import startfail
    from station_server import desktop
    home = tmp_path / "home"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop, "app_executable", lambda: tmp_path / "station-server-helper")
    monkeypatch.setattr(cli, "_running", lambda port: False)
    (home).mkdir()
    (home / startfail.FILE).write_text("left by an earlier start")

    def popen(cmd, **kw):
        assert not (home / startfail.FILE).exists()  # cleared before the helper starts
        assert kw["env"][desktop.CHILD_ENV] == "1" and kw["env"][startfail.WAITED_ON] == "1"
        startfail.note(home, "Something went wrong as it started: config.json isn't valid JSON")
        return _StoppedHelper()

    monkeypatch.setattr(subprocess, "Popen", popen)
    started = time.monotonic()
    assert cli._hand_over(8799, "http://127.0.0.1:8799/", home) == 1
    assert time.monotonic() - started < 5
    assert dialogs == [("Station Server couldn't start",
                        "Something went wrong as it started: config.json isn't valid JSON\n\n"
                        f"More in its log: {home / 'station-server.log'}")]


def test_a_port_in_use_is_said_by_the_app_and_noted_by_its_helper(monkeypatch, tmp_path, dialogs):
    from station_server import desktop
    home = tmp_path / "home"
    monkeypatch.setenv("STATION_SERVER_HOME", str(home))
    # A downloaded app that runs Station Server itself (as on Windows; any
    # but the Mac, whose app hands over to its helper).
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(cli, "_log_to_file", lambda home: None)
    monkeypatch.setattr(cli, "_replace_older", lambda port, url: None)
    monkeypatch.setattr(desktop.Login, "refresh", lambda self: False)
    monkeypatch.setattr(cli, "_running", lambda port: False)
    import station_server.web as web
    monkeypatch.setattr(web, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    monkeypatch.delenv(desktop.CHILD_ENV, raising=False)
    assert cli.main(["app", "--no-window", "--port", "8799"]) == 1
    assert dialogs[0][1].startswith("Something else is using port 8799, which Station Server needs (in use).")
    # Its helper (the Mac app's), which the app waits for, leaves the same for the app instead.
    from station_appkit import startfail
    dialogs.clear()
    monkeypatch.setenv(desktop.CHILD_ENV, "1")
    monkeypatch.setattr(startfail, "_waited_on", True)
    assert cli.main(["app", "--no-window", "--port", "8799"]) == 1
    assert dialogs == [] and "port 8799" in (home / "start-failed.txt").read_text()


def test_started_at_login_it_says_why_itself_and_once_an_hour(monkeypatch, tmp_path, dialogs):
    """Started at login (no window, nobody waiting), it says why itself. On
    a Mac, start at login tries again every 30 seconds: the same reason is
    said once, then only logged, for an hour."""
    from station_appkit import startfail
    from station_server import desktop
    home = tmp_path / "home"
    monkeypatch.setenv("STATION_SERVER_HOME", str(home))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(cli, "_log_to_file", lambda home: None)
    monkeypatch.setattr(cli, "_replace_older", lambda port, url: None)
    monkeypatch.setattr(desktop.Login, "refresh", lambda self: False)
    monkeypatch.setattr(cli, "_running", lambda port: False)
    import station_server.web as web
    monkeypatch.setattr(web, "make_server", lambda app, port: (_ for _ in ()).throw(OSError("in use")))
    monkeypatch.setenv(desktop.CHILD_ENV, "1")
    monkeypatch.setattr(startfail, "_waited_on", False)
    for _ in range(3):  # tried again, and again
        assert cli.main(["app", "--no-window", "--port", "8799"]) == 1
    assert len(dialogs) == 1 and dialogs[0][1].startswith("Something else is using port 8799")
    assert not (home / "start-failed.txt").exists()


def test_anything_unexpected_at_start_is_said_in_the_app_and_raised_in_a_terminal(monkeypatch, tmp_path, dialogs):
    monkeypatch.setenv("STATION_SERVER_HOME", str(tmp_path / "home"))

    def broken(args):
        raise ValueError("bad state")

    monkeypatch.setattr(cli, "_app", broken)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    with pytest.raises(ValueError):
        cli.main(["app"])
    assert dialogs == []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert cli.main(["app"]) == 1
    assert dialogs[0][1].startswith("Something went wrong as it started: bad state")
