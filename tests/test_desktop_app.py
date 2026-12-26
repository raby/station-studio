"""The downloaded Station Studio app: launcher, Quit, new-version check
and Update now (station_studio/desktop.py, updates.py, selfupdate.py)."""
from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from station_studio import __version__, appsettings, desktop, selfupdate, updates
from station_studio.appinfo import APP
from station_studio.selfupdate import Updater

NEXT = "99.0.0"


# ---------- new versions and Update now: Station Studio's own ----------
# The work is station_appkit's (appkit/tests); these check Studio's part.


def release(name, data):
    return {"assets": [{"name": name, "browser_download_url": f"{APP.download_prefix}studio-v{NEXT}/{name}",
                        "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "size": len(data)}]}


class Opener:
    def __init__(self, data):
        self.data = data

    def __call__(self, req, timeout=None):
        return io.BytesIO(self.data)


def test_newest_release_reads_only_studio_releases():
    releases = [
        {"tag_name": "player-v9.0.0"},  # Station Player's own releases share the repo
        {"tag_name": "v3.0.0"},  # PyPI tags carry no downloads
        {"tag_name": "studio-v1.7.0"},
        {"tag_name": "studio-v1.10.0", "draft": True},
        {"tag_name": "studio-v1.6.0"},
    ]
    assert updates.newest_release(releases) == "1.7.0"
    assert updates.is_newer("1.10.0", "1.9.0")


def test_latest_version_is_asked_once_a_day(tmp_path):
    cache = tmp_path / "update-check.json"
    asked = []
    assert updates.latest_version(cache, fetch=lambda: asked.append(1) or "1.7.0", now=1000) == "1.7.0"
    assert updates.latest_version(cache, fetch=lambda: asked.append(1) or "1.8.0", now=2000) == "1.7.0"
    assert asked == [1]


def test_studio_downloads_and_release_page():
    from station_appkit.selfupdate import asset_name

    assert APP.name == "Station Studio" and APP.port == 8001 and APP.version == __version__
    assert asset_name(APP, "1.6.0", "windows") == "StationStudio-1.6.0-windows-setup.exe"
    assert asset_name(APP, "1.6.0", "mac", "arm64") == "StationStudio-1.6.0-mac-apple-silicon.dmg"
    assert selfupdate.release_page("1.6.0") == "https://github.com/raby/station-studio/releases/tag/studio-v1.6.0"
    assert selfupdate.install_kind() is None  # tests aren't the downloaded app


def test_mac_update_restarts_the_helper(tmp_path, monkeypatch):
    app = tmp_path / "Station Studio.app"
    app.mkdir()
    name = f"StationStudio-{NEXT}-mac-apple-silicon.dmg"
    monkeypatch.setattr(selfupdate._selfupdate.platform, "machine", lambda: "arm64")
    launched, quits = [], []
    up = Updater(lambda: quits.append(1), port=8070, kind="mac", get_json=lambda u: release(name, b"dmg"),
                 opener=Opener(b"dmg"), launch=launched.append)
    monkeypatch.setattr(up, "mac_app", lambda: app)
    monkeypatch.setattr(up, "mac_unpack", lambda dmg, a, v: tmp_path / "new.app")
    up.start(NEXT)
    up.thread.join(5)
    assert up.status()["stage"] == "restarting" and quits == [1]
    [[sh, script]] = launched
    text = Path(script).read_text()
    assert sh == "/bin/sh" and str(os.getpid()) in text and "new.app" in text
    assert f"Contents/MacOS/{selfupdate.MAC_HELPER}" in text and "--no-browser" in text and "8070" in text


def test_only_the_downloaded_apps_update():
    with pytest.raises(ValueError, match="Mac and Windows"):
        Updater(lambda: None, kind="none").start(NEXT)
    with pytest.raises(ValueError, match="Station Studio .* is already up to date"):
        Updater(lambda: None, kind="windows").start(__version__)


# ---------- the app's own routes ----------


def make_app(kind="mac", latest=None, port=8001, home=None, login=None):
    stops = []
    home = home or Path(tempfile.mkdtemp())
    login = login or appsettings.Login(home, "linux", command=["station-studio", "app", "--no-browser"])
    desk = desktop.DesktopState(port, lambda: stops.append(1), kind=kind,
                                cache=Path(os.devnull), fetch_latest=lambda: latest,
                                home=home, login=login, browser="Google Chrome")
    desk.latest = latest
    app = FastAPI()

    @app.get("/{spa_path:path}")
    def catch_all(spa_path: str):  # stands in for the page's catch-all
        return {"page": spa_path}

    desktop.attach_routes(app, desk)
    client = TestClient(app, base_url=f"http://127.0.0.1:{port}")
    return client, desk, stops


def test_api_app_state_wins_over_the_page_catch_all():
    client, desk, _ = make_app(latest=NEXT)
    state = client.get("/api/app").json()
    assert state["app"] is True and state["version"] == __version__
    assert state["can_update"] is True and state["latest"] == NEXT
    assert state["release_page"].endswith(f"/releases/tag/studio-v{NEXT}")
    assert state["update"] is None


def test_api_app_says_what_the_new_version_changes(tmp_path):
    # Update now's What's new: from the cache the daily check keeps.
    import json
    cache = tmp_path / "update-check.json"
    notes = {NEXT: {"version": NEXT, "date": None, "intro": [], "groups": [{"heading": "Added", "items": ["Sorting."]}]}}
    desk = desktop.DesktopState(8001, lambda: None, kind="mac", cache=cache,
                                fetch_latest=lambda: (NEXT, notes), home=tmp_path, browser="Google Chrome")
    assert desk.state()["latest_notes"] == []
    desk.check_for_updates(force=True)
    assert json.loads(cache.read_text())["notes"] == notes
    assert desk.state()["latest_notes"] == [notes[NEXT]]


def test_api_app_hides_versions_that_arent_newer():
    client, _, _ = make_app(latest=__version__)
    assert client.get("/api/app").json()["latest"] is None
    client, _, _ = make_app(kind=None, latest=NEXT)
    assert client.get("/api/app").json()["can_update"] is False


def test_quit_needs_the_header_and_this_computer():
    client, desk, stops = make_app()
    assert client.post("/api/app/quit").status_code == 403
    assert client.post("/api/app/quit", headers={desktop.API_HEADER: "1", "Host": "evil.example:8001"}).status_code == 403
    assert client.post("/api/app/quit", headers={desktop.API_HEADER: "1"}).json() == {"ok": True}
    for _ in range(50):
        if stops:
            break
        time.sleep(0.02)
    assert stops == [1]


def test_update_route(monkeypatch):
    client, desk, _ = make_app(latest=NEXT)
    started = []
    monkeypatch.setattr(desk.updater, "start", lambda v: started.append(v))
    assert client.post("/api/app/update", json={"version": NEXT}).status_code == 403
    assert client.post("/api/app/update", json={"version": NEXT}, headers={desktop.API_HEADER: "1"}).status_code == 200
    assert started == [NEXT]

    def refuse(v):
        raise ValueError("Station Studio is already updating")

    monkeypatch.setattr(desk.updater, "start", refuse)
    r = client.post("/api/app/update", json={"version": NEXT}, headers={desktop.API_HEADER: "1"})
    assert r.status_code == 400 and r.json()["detail"] == "Station Studio is already updating"


def test_plain_server_says_it_isnt_the_app():
    """`serve` / Docker answer /api/app too, so the page shows no app bar."""
    from api.main import app

    assert TestClient(app, base_url="http://localhost").get("/api/app").json() == {"service": "station-studio", "app": False}


def test_check_for_updates_only_in_the_downloaded_apps(tmp_path):
    asked = []
    desk = desktop.DesktopState(8001, lambda: None, kind="", cache=tmp_path / "c.json",
                                fetch_latest=lambda: asked.append(1) or NEXT)
    assert desk.check_for_updates() is None and not asked
    desk = desktop.DesktopState(8001, lambda: None, kind="windows", cache=tmp_path / "c.json",
                                fetch_latest=lambda: asked.append(1) or NEXT)
    assert desk.check_for_updates() == NEXT and asked == [1]


# ---------- the launcher ----------


def test_outdated_only_for_older_apps():
    assert desktop.outdated({"app": True, "version": "0.1.0"})
    assert not desktop.outdated({"app": True, "version": __version__})
    assert not desktop.outdated({"app": False})  # `serve` or Docker: left alone


def test_second_open_just_shows_the_running_copy(monkeypatch):
    shown = []
    monkeypatch.setattr(desktop, "running_instance", lambda base: {"service": "station-studio", "app": True,
                                                                   "version": __version__})
    monkeypatch.setattr(desktop, "open_browser", shown.append)
    monkeypatch.setattr(desktop, "serve", lambda *a: pytest.fail("must not start a second server"))
    assert desktop.main(["--port", "8123"]) == 0
    assert shown == ["http://127.0.0.1:8123/"]
    shown.clear()
    assert desktop.main(["--port", "8123", "--no-browser"]) == 0 and shown == []


def test_starts_when_nothing_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: True)
    monkeypatch.setattr(desktop, "serve", lambda port, show: calls.append((port, show)) or 0)
    assert desktop.main(["--port", "8124", "--no-browser", "-psn_0_12345"]) == 0
    assert calls == [(8124, False)]


def test_station_studio_link_starts_it_without_a_window(monkeypatch):
    # The installed app's window, opened from the Dock while Station
    # Studio wasn't running, asks for station-studio://start.
    calls = []
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: True)
    monkeypatch.setattr(desktop, "serve", lambda port, show: calls.append((port, show)) or 0)
    assert desktop.main(["station-studio://start"]) == 0
    assert desktop.main(["--port", "8126", "STATION-STUDIO://start"]) == 0
    assert calls == [(desktop.DEFAULT_PORT, False), (8126, False)]


def test_station_studio_open_link_starts_it_with_its_window(monkeypatch):
    # Station Player's and Server's Help open Station Studio with
    # station-studio://open: as clicking its icon, window and all.
    calls = []
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: True)
    monkeypatch.setattr(desktop, "serve", lambda port, show: calls.append((port, show)) or 0)
    assert desktop.main(["station-studio://open"]) == 0
    assert desktop.main(["STATION-STUDIO://open/"]) == 0
    assert calls == [(desktop.DEFAULT_PORT, True), (desktop.DEFAULT_PORT, True)]
    assert desktop.link_opens_window("station-studio:open")
    assert not desktop.link_opens_window("station-studio://start")
    assert not desktop.link_opens_window("station-studio://opener")


def test_port_taken_by_something_else(monkeypatch, capsys):
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: False)
    monkeypatch.setattr(desktop, "wait_for", lambda base, s: False)
    assert desktop.main(["--port", "8125", "--no-browser"]) == 1
    assert "port 8125" in capsys.readouterr().err


def test_downloaded_app_replaces_an_older_copy(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop, "_log_to_file", lambda: None)
    monkeypatch.setattr(desktop, "_mac_app_itself", lambda: False)
    monkeypatch.setattr(desktop, "running_instance", lambda base: {"service": "station-studio", "app": True,
                                                                   "version": "0.0.1"})
    quits, served = [], []
    monkeypatch.setattr(desktop, "quit_instance", lambda base: quits.append(base) or True)
    monkeypatch.setattr(desktop, "port_free", lambda port: True)
    monkeypatch.setattr(desktop, "serve", lambda port, show: served.append(port) or 0)
    assert desktop.main(["--no-browser"]) == 0
    assert quits == ["http://127.0.0.1:8001/"] and served == [8001]


def _mac_app(monkeypatch, tmp_path, running):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop, "_log_to_file", lambda: None)
    monkeypatch.setattr(desktop, "_mac_app_itself", lambda: True)
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.delenv("STATION_STUDIO_TAB", raising=False)
    monkeypatch.setattr(desktop, "running_instance", lambda base: running)
    monkeypatch.setattr(desktop, "serve", lambda *a: pytest.fail("the app itself must not serve"))
    windows, helpers = [], []
    monkeypatch.setattr(desktop, "_own_mac_window", lambda base: windows.append(base) or 0)
    monkeypatch.setattr(desktop, "_start_mac_helper", lambda port, base: helpers.append(port) or 0)
    monkeypatch.setattr(desktop, "wait_for", lambda base, s: True)
    monkeypatch.setattr(desktop, "_offer_move", lambda base: False)  # in Applications
    return windows, helpers


def test_mac_app_moving_to_applications_leaves_it_to_the_moved_one(monkeypatch, tmp_path):
    windows, helpers = _mac_app(monkeypatch, tmp_path, None)
    offered = []
    monkeypatch.setattr(desktop, "_offer_move", lambda base: offered.append(base) or True)
    assert desktop.main([]) == 0
    assert offered == ["http://127.0.0.1:8001/"] and windows == [] and helpers == []
    # Started without a window (at login, or by a link): nobody to ask.
    offered.clear()
    assert desktop.main(["--no-browser"]) == 0
    assert offered == []


def test_the_move_offer_stops_a_copy_running_without_its_window(monkeypatch):
    from station_appkit import macmove

    from station_studio import window
    got = {}
    monkeypatch.setattr(window, "mac_app_bundle", lambda: Path("/Volumes/Station Studio/Station Studio.app"))
    monkeypatch.setattr(macmove, "offer", lambda app, bundle, quit_running: got.update(
        app=app, bundle=bundle, quit_running=quit_running) or True)
    assert desktop._offer_move("http://127.0.0.1:8001/") is True
    assert got["app"] == APP and got["bundle"] == Path("/Volumes/Station Studio/Station Studio.app")
    quits = []
    monkeypatch.setattr(desktop, "quit_instance", lambda base: quits.append(base) or True)
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    got["quit_running"]()
    assert quits == []  # nothing running
    monkeypatch.setattr(desktop, "running_instance", lambda base: {"service": "station-studio", "app": True})
    got["quit_running"]()
    assert quits == ["http://127.0.0.1:8001/"]


def test_run_from_the_disk_image_the_page_offers_the_move_first(monkeypatch):
    from station_studio import window
    client, desk, _ = make_app()
    assert client.get("/api/app").json()["move_first"] is False
    for place, first in (("/Volumes/Station Studio/Station Studio.app", True),
                         ("/private/var/folders/x/T/AppTranslocation/A/d/Station Studio.app", True),
                         ("/Applications/Station Studio.app", False)):
        monkeypatch.setattr(window, "mac_app_bundle", lambda place=place: Path(place))
        client, desk, _ = make_app()
        assert client.get("/api/app").json()["move_first"] is first, place


def test_mac_app_is_station_studios_own_window(monkeypatch, tmp_path):
    windows, helpers = _mac_app(monkeypatch, tmp_path, None)
    assert desktop.main([]) == 0
    assert helpers == [desktop.DEFAULT_PORT] and windows == ["http://127.0.0.1:8001/"]


def test_mac_app_window_shows_the_copy_already_running(monkeypatch, tmp_path):
    windows, helpers = _mac_app(monkeypatch, tmp_path, {"service": "station-studio", "app": True,
                                                        "version": __version__})
    assert desktop.main([]) == 0
    assert helpers == [] and windows == ["http://127.0.0.1:8001/"]


def test_mac_app_without_its_own_window_opens_the_browser(monkeypatch, tmp_path):
    windows, helpers = _mac_app(monkeypatch, tmp_path, {"service": "station-studio", "app": True,
                                                        "version": __version__})
    appsettings.save(tmp_path, {"own_window": False})
    shown = []
    monkeypatch.setattr(desktop, "open_browser", shown.append)
    assert desktop.main([]) == 0
    assert windows == [] and shown == ["http://127.0.0.1:8001/"]
    # A station-studio: link starts it with no window at all.
    appsettings.save(tmp_path, {"own_window": True})
    assert desktop.main(["station-studio://start"]) == 0 and windows == []


def test_window_route_opens_the_mac_apps_own_window(monkeypatch):
    client, desk, _ = make_app()
    h = {desktop.API_HEADER: "1"}
    assert client.get("/api/app").json()["mac_app"] is False
    assert client.post("/api/app/window", headers=h).status_code == 409
    opened = []
    monkeypatch.setattr(desktop, "open_browser", opened.append)
    desk.mac_app = True
    assert client.post("/api/app/window").status_code == 403
    assert client.post("/api/app/window", headers=h).json() == {"ok": True}
    for _ in range(50):
        if opened:
            break
        time.sleep(0.02)
    assert opened == ["http://127.0.0.1:8001/"]


def test_cli_app_subcommand_hands_over(monkeypatch):
    from click.testing import CliRunner

    from station_studio.cli import main

    seen = []
    monkeypatch.setattr(desktop, "main", lambda argv: seen.append(argv) or 0)
    result = CliRunner().invoke(main, ["app", "--port", "8126", "--no-browser"])
    assert result.exit_code == 0, result.output
    assert seen == [["--port", "8126", "--no-browser"]]


@pytest.mark.slow
def test_app_serves_and_quits_from_the_page(tmp_path):
    """The real thing: `station-studio app` starts on a free port with its
    data in STATION_STUDIO_HOME, answers /api/app, and Quit stops it."""
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "STATION_STUDIO_HOME": str(tmp_path / "home")}
    env.pop("STATION_STUDIO_DB_URL", None)
    env.pop("STATION_STUDIO_STATIONS_DIR", None)
    proc = subprocess.Popen([sys.executable, "-m", "station_studio.desktop", "--no-browser", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}/"
    try:
        assert desktop.wait_for(base, 60), proc.stdout.read() if proc.poll() is not None else "no answer"
        state = desktop.running_instance(base)
        assert state["app"] is True and state["version"] == __version__
        assert (tmp_path / "home" / "station_studio.db").is_file()
        assert desktop.quit_instance(base)
        assert proc.wait(15) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def test_settings_route_changes_the_app_settings(tmp_path, monkeypatch):
    client, desk, _ = make_app(home=tmp_path)
    state = client.get("/api/app").json()
    assert state["settings"] == {"own_window": True, "check_updates": True, "appearance": "dark"}
    assert state["login"] is False and state["browser"] == "Google Chrome"
    assert client.post("/api/app/settings", json={"login": True}).status_code == 403
    h = {desktop.API_HEADER: "1"}
    state = client.post("/api/app/settings", json={"own_window": False, "login": True}, headers=h).json()
    assert state["settings"] == {"own_window": False, "check_updates": True, "appearance": "dark"} and state["login"] is True
    assert (tmp_path / ".config" / "autostart" / "station-studio.desktop").exists()
    state = client.post("/api/app/settings", json={"check_updates": False, "login": False}, headers=h).json()
    assert state["settings"] == {"own_window": False, "check_updates": False, "appearance": "dark"} and state["login"] is False

    def broken(on):
        raise OSError("read-only")

    monkeypatch.setattr(desk.login, "set", broken)
    r = client.post("/api/app/settings", json={"login": True}, headers=h)
    assert r.status_code == 400 and "read-only" in r.json()["detail"]


def test_check_now_route_asks_github_even_with_daily_checks_off(tmp_path):
    asked = []
    client, desk, _ = make_app(home=tmp_path)
    desk._fetch_latest = lambda: asked.append(1) or NEXT
    desk.cache = tmp_path / "c.json"
    appsettings.save(tmp_path, {"check_updates": False})
    assert desk.check_for_updates() is None and not asked  # the daily look is off
    assert client.post("/api/app/check").status_code == 403
    state = client.post("/api/app/check", headers={desktop.API_HEADER: "1"}).json()
    assert state["latest"] == NEXT and asked == [1]


def test_turning_notices_off_clears_the_one_showing(tmp_path):
    client, desk, _ = make_app(home=tmp_path)
    desk.latest = NEXT
    h = {desktop.API_HEADER: "1"}
    assert client.get("/api/app").json()["latest"] == NEXT
    state = client.post("/api/app/settings", json={"check_updates": False}, headers=h).json()
    assert state["latest"] is None


def test_open_browser_follows_the_own_window_setting(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.setattr("station_studio.window.open_ui", lambda url, home, own_window, tab: seen.append(own_window) or "tab")
    monkeypatch.delenv("STATION_STUDIO_TAB", raising=False)
    desktop.open_browser("http://127.0.0.1:8001/")
    appsettings.save(tmp_path, {"own_window": False})
    desktop.open_browser("http://127.0.0.1:8001/")
    assert seen == [True, False]


def test_reveal_shows_what_is_in_the_exports_folder_and_nothing_else(monkeypatch, tmp_path):
    exports = (tmp_path / "exports").resolve()
    monkeypatch.setenv("STATION_STUDIO_EXPORT_DIR", str(exports))
    week = exports / "rebirth-radio" / "020.xml"
    week.parent.mkdir(parents=True)
    week.write_text("<plist/>")
    (tmp_path / "secret.txt").write_text("not yours")
    shown = []

    def fake_reveal(path):
        if not Path(path).exists():
            raise FileNotFoundError(f"{path} isn't there any more")
        shown.append(Path(path))

    monkeypatch.setattr(desktop, "reveal", fake_reveal)
    client, desk, _ = make_app()
    h = {desktop.API_HEADER: "1"}
    # Only from this computer, as the other app routes.
    assert client.post("/api/app/reveal", json={"path": str(week)}).status_code == 403
    assert client.post("/api/app/reveal", json={"path": str(week)},
                       headers={**h, "Host": "evil.example:8001"}).status_code == 403
    # An exported week, shown selected.
    assert client.post("/api/app/reveal", json={"path": str(week)}, headers=h).json() == {"ok": True}
    # The folder itself.
    assert client.post("/api/app/reveal", json={"path": str(exports)}, headers=h).status_code == 200
    assert shown == [week, exports]
    # Nothing outside it, however it's written.
    for outside in (tmp_path / "secret.txt", exports / ".." / "secret.txt", "~/.ssh"):
        r = client.post("/api/app/reveal", json={"path": str(outside)}, headers=h)
        assert r.status_code == 403, outside
    # A week since deleted.
    r = client.post("/api/app/reveal", json={"path": str(exports / "gone" / "001.xml")}, headers=h)
    assert r.status_code == 404 and "isn't there" in r.json()["detail"]
    assert len(shown) == 2
    # Before anything has been exported, the folder is made so it can be shown.
    fresh = (tmp_path / "fresh").resolve()
    monkeypatch.setenv("STATION_STUDIO_EXPORT_DIR", str(fresh))
    assert client.post("/api/app/reveal", json={"path": str(fresh)}, headers=h).status_code == 200
    assert fresh.is_dir() and shown[-1] == fresh
    # Nothing on this computer to show it with.
    monkeypatch.setattr(desktop, "reveal", lambda p: (_ for _ in ()).throw(OSError("There's no Files here")))
    r = client.post("/api/app/reveal", json={"path": str(fresh)}, headers=h)
    assert r.status_code == 500 and "Couldn't show it: There's no Files here" in r.json()["detail"]


def test_reveal_shows_a_backup_studio_kept_too(monkeypatch, tmp_path):
    """Settings › Backup shows where what was here before a restore went:
    backups/ beside the database, and only that besides the exports."""
    monkeypatch.setenv("STATION_STUDIO_EXPORT_DIR", str((tmp_path / "exports").resolve()))
    monkeypatch.setenv("STATION_STUDIO_DB_URL", f"sqlite:///{tmp_path}/home/station_studio.db")
    kept = tmp_path / "home" / "backups" / "before-restore-20261204-093000.zip"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"PK")
    (tmp_path / "home" / "station_studio.db").write_bytes(b"")
    shown = []
    monkeypatch.setattr(desktop, "reveal", lambda path: shown.append(Path(path)))
    client, desk, _ = make_app()
    h = {desktop.API_HEADER: "1"}
    assert client.post("/api/app/reveal", json={"path": str(kept)}, headers=h).json() == {"ok": True}
    assert shown == [kept.resolve()]
    r = client.post("/api/app/reveal", json={"path": str(tmp_path / "home" / "station_studio.db")}, headers=h)
    assert r.status_code == 403  # the database itself: no
    # A Studio whose database isn't a file has no backups folder: exports only.
    monkeypatch.setenv("STATION_STUDIO_DB_URL", "sqlite:///:memory:")
    assert client.post("/api/app/reveal", json={"path": str(kept)}, headers=h).status_code == 403


def test_app_state_names_the_file_manager(monkeypatch):
    client, _, _ = make_app()
    assert client.get("/api/app").json()["file_manager"] in ("Finder", "File Explorer", "Files")


def test_asking_whats_on_the_port_lets_a_404_go_closed():
    """Something else answering 404 is dropped as "not Station Studio":
    the error is a response too, so it's closed, not left to the gc."""
    import gc
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from station_studio import desktop

    class NotFound(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        do_POST = do_GET

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), NotFound)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_address[1]}/"
        assert desktop._get(base + "api/app/state") is None
        assert desktop.quit_instance(base) is False
        gc.collect()  # would warn here if one weren't closed
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_mac_window_opens_in_the_saved_appearance(monkeypatch, tmp_path):
    import types

    monkeypatch.setenv("STATION_STUDIO_HOME", str(tmp_path))
    got = {}
    fake = types.SimpleNamespace(run=lambda base, **kw: got.update(kw) or 0)
    monkeypatch.setitem(sys.modules, "station_studio.macwindow", fake)
    import station_studio
    monkeypatch.setattr(station_studio, "macwindow", fake, raising=False)
    assert desktop._own_mac_window("http://127.0.0.1:8001/") == 0
    assert got["appearance"] == "dark"  # none saved: the default
    appsettings.save(tmp_path, {"appearance": "system"})
    desktop._own_mac_window("http://127.0.0.1:8001/")
    assert got["appearance"] == "system"


# ---------- when it can't start, it says why (item 37) ----------


@pytest.fixture
def dialogs(monkeypatch):
    """What the downloaded app's "couldn't start" dialogs said."""
    from station_appkit import startfail
    shown = []
    monkeypatch.setattr(startfail, "_dialog", lambda title, detail: shown.append((title, detail)))
    return shown


class _StoppedHelper:
    """A helper process as Popen gives it: stopped with `code`, or still
    running (None)."""

    def __init__(self, code=1):
        self.code = code

    def poll(self):
        return self.code


def test_mac_app_says_why_its_helper_stopped_without_waiting_out_the_minute(monkeypatch, tmp_path, dialogs):
    """The helper can't start (here, the copy before an update can't be
    made): it notes why and stops; the app, seeing it stop, says so at once."""
    _mac_app(monkeypatch, tmp_path, None)
    monkeypatch.setattr(desktop, "_start_mac_helper", _REAL_START_HELPER)
    (tmp_path / "start-failed.txt").write_text("left by an earlier start")

    def popen(cmd, **kw):
        from station_appkit import startfail
        assert not (tmp_path / "start-failed.txt").exists()  # cleared before the helper starts
        assert kw["env"][startfail.WAITED_ON] == "1"  # it waits, so the helper leaves why for it
        startfail.note(tmp_path, "Couldn't save a copy of the database before updating it.")
        return _StoppedHelper()

    monkeypatch.setattr(desktop.subprocess, "Popen", popen)
    started = time.monotonic()
    assert desktop.main([]) == 1
    assert time.monotonic() - started < 5
    assert dialogs == [("Station Studio couldn't start",
                        "Couldn't save a copy of the database before updating it.\n\n"
                        f"More in its log: {tmp_path / 'station-studio.log'}")]


def test_mac_app_says_when_its_helper_never_answers(monkeypatch, tmp_path, dialogs):
    _mac_app(monkeypatch, tmp_path, None)
    monkeypatch.setattr(desktop, "_start_mac_helper", _REAL_START_HELPER)
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda cmd, **kw: _StoppedHelper(None))
    monkeypatch.setattr(desktop.startfail, "wait_for_helper", lambda *a, **k: False)
    assert desktop.main([]) == 1
    assert dialogs[0][1].startswith("It didn't answer within 90 seconds of starting. It may still be starting")


def test_mac_app_says_when_its_helper_stopped_without_a_word(monkeypatch, tmp_path, dialogs):
    _mac_app(monkeypatch, tmp_path, None)
    monkeypatch.setattr(desktop, "_start_mac_helper", _REAL_START_HELPER)
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda cmd, **kw: _StoppedHelper(-9))
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    assert desktop.main([]) == 1
    assert dialogs[0][1].startswith("It stopped as it started (exit code -9), before it could say why.")


def test_the_helper_leaves_why_for_the_app_waiting_and_shows_nothing_itself(monkeypatch, tmp_path, dialogs):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "executable", str(tmp_path / selfupdate.MAC_HELPER))
    monkeypatch.setattr(desktop, "_log_to_file", lambda: None)
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: False)
    monkeypatch.setattr(desktop, "wait_for", lambda base, s: False)
    monkeypatch.setattr(desktop.startfail, "_waited_on", True)  # the app started it, and waits
    assert desktop.main(["--no-browser"]) == 1
    assert dialogs == []
    assert "port 8001" in (tmp_path / "start-failed.txt").read_text()


def test_the_helper_started_at_login_or_by_update_now_says_why_itself(monkeypatch, tmp_path, dialogs):
    """Nobody waits for a helper started at login, or by Update now: a note
    would go unread (and be cleared at the next start), so it says why."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "executable", str(tmp_path / selfupdate.MAC_HELPER))
    monkeypatch.setattr(desktop, "_log_to_file", lambda: None)
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: False)
    monkeypatch.setattr(desktop, "wait_for", lambda base, s: False)
    monkeypatch.setattr(desktop.startfail, "_waited_on", False)
    assert desktop.main(["--no-browser"]) == 1
    assert dialogs[0][1].startswith("Something else is using port 8001, which Station Studio needs.")
    assert not (tmp_path / "start-failed.txt").exists()


def test_windows_app_says_when_its_port_is_taken(monkeypatch, tmp_path, dialogs):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(desktop, "_log_to_file", lambda: None)
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "running_instance", lambda base: None)
    monkeypatch.setattr(desktop, "port_free", lambda port: False)
    monkeypatch.setattr(desktop, "wait_for", lambda base, s: False)
    assert desktop.main([]) == 1
    assert dialogs[0][0] == "Station Studio couldn't start"
    assert dialogs[0][1].startswith("Something else is using port 8001, which Station Studio needs.")
    assert not (tmp_path / "start-failed.txt").exists()  # told, not noted


def test_serve_says_why_when_its_data_cant_be_got_ready(monkeypatch, tmp_path, dialogs):
    from station_studio import bootstrap as boot
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)

    def copy_fails(**kw):
        raise boot.CopyBeforeUpdateError("Couldn't save a copy of the database before updating it (disk full).")

    monkeypatch.setattr(boot, "bootstrap", copy_fails)
    assert desktop.serve(8001, False) == 1
    assert dialogs[-1][1].startswith("Couldn't save a copy of the database before updating it (disk full).")

    def migration_fails(**kw):
        raise RuntimeError("no such column: week.plays")

    monkeypatch.setattr(boot, "bootstrap", migration_fails)
    assert desktop.serve(8001, False) == 1
    assert dialogs[-1][1].startswith("It couldn't get its data ready to use: no such column: week.plays")


def test_anything_unexpected_at_start_is_said_in_the_app_and_raised_in_a_terminal(monkeypatch, tmp_path, dialogs):
    def broken(argv):
        raise ValueError("bad state")

    monkeypatch.setattr(desktop, "main", broken)
    monkeypatch.setattr(desktop, "get_home", lambda: tmp_path)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    with pytest.raises(ValueError):
        desktop.run([])
    assert dialogs == []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert desktop.run([]) == 1
    assert dialogs[0][1].startswith("Something went wrong as it started: bad state")


_REAL_START_HELPER = desktop._start_mac_helper
