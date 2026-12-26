"""Station Studio as an app you open, rather than a command you run.

What the downloaded Mac and Windows apps run (see packaging/), and what
`station-studio app` runs from a terminal. It starts the same server as
`station-studio serve` on 127.0.0.1:8001 and opens it in the browser.
Opening the app again while it runs just opens the browser again. The
page gets a small bar with Quit and, in the downloaded apps, a notice
with Update now when a newer version is out.

The data folder is the usual one (~/.station-studio, or
$STATION_STUDIO_HOME), so the app, `station-studio serve` and updates
all share the same stations, pools, playlists and exports.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from station_appkit import macmove, startfail
from station_appkit.applog import log_to_file
from station_appkit.window import file_manager, reveal

from station_studio import __version__, appsettings, selfupdate, updates
from station_studio.home import get_home

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8001
# station-studio://start starts Station Studio without opening a window:
# the window asking (the installed app opened from the Dock while Station
# Studio wasn't running, see web/static/offline.js) is already open. The
# Mac app registers it in its Info.plist, the Windows setup in the
# registry (packaging/).
# station-studio://open starts it as clicking its icon does, window and all
# (or shows the window of the copy already running): how the other two
# apps' Help opens it ("The other Station apps").
URL_SCHEME = "station-studio"
# Sent with every request that changes something, so another website open
# in the browser can't (browsers won't send a custom header cross-site
# without a CORS go-ahead, which this server never gives).
API_HEADER = "X-Station-Studio"

# Talking to ourselves on 127.0.0.1 must never go through a proxy: a
# system proxy without a localhost exception would hide the running copy.
_local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _local_open(*args, **kwargs):
    """_local.open, but an HTTP error comes out closed: these calls only
    ask whether something answers, and drop the error, which is a response
    too (left to the garbage collector, a leak 3.13+ warns of)."""
    try:
        return _local.open(*args, **kwargs)
    except urllib.error.HTTPError as exc:
        if exc.fp is not None:
            exc.close()
        raise


def _get(url: str, timeout: float = 2):
    try:
        with _local_open(url, timeout=timeout) as resp:
            return json.load(resp)
    except Exception:
        return None


def running_instance(base: str) -> dict | None:
    """What's answering at `base`: the app's own state, {"service":
    "station-studio"} for a Station Studio started some other way
    (`serve`, Docker), or None when nothing is."""
    state = _get(base + "api/app")
    if isinstance(state, dict) and state.get("service") == "station-studio":
        return state
    # Versions before the app answer only the API.
    meta = _get(base + "api/meta")
    if isinstance(meta, dict) and "strategies" in meta:
        return {"service": "station-studio"}
    return None


def outdated(state: dict) -> bool:
    """True when the app answering should make way for this one: it's an
    older version, left running after an update or by an earlier copy."""
    return bool(state.get("app")) and updates.is_newer(__version__, str(state.get("version", "")))


def quit_instance(base: str) -> bool:
    """Ask the app at `base` to quit. True once it has gone."""
    req = urllib.request.Request(base + "api/app/quit", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", API_HEADER: "1"})
    try:
        _local_open(req, timeout=10).close()
    except Exception as exc:
        logger.warning("Could not ask the older Station Studio to quit: %s", exc)
        return False
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if running_instance(base) is None:
            return True
        time.sleep(0.2)
    return False


def wait_for(base: str, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if running_instance(base) is not None:
            return True
        time.sleep(0.2)
    return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            # As uvicorn does: connections left over from a copy that just
            # quit (after an update, say) mustn't count as the port in use.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _browser_tab(url: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", url], check=False, timeout=30)
    else:
        webbrowser.open(url)


def own_window() -> bool:
    """Whether Station Studio opens in a window of its own (Settings ›
    App); STATION_STUDIO_TAB=1 always uses a browser tab."""
    return appsettings.load(get_home())["own_window"] and not os.environ.get("STATION_STUDIO_TAB")


def open_browser(url: str) -> None:
    """Show Station Studio: in the Mac app's own window, or in a window
    of its own when Chrome, Edge or Brave is installed (as Station Player
    does), else a browser tab."""
    from station_studio.window import open_ui

    home = get_home()
    try:
        how = open_ui(url, home, own_window=own_window(), tab=_browser_tab)
        logger.info("Opened %s in a %s", url, how)
    except Exception as exc:
        logger.warning("Could not open the browser at %s: %s", url, exc)


def _log_to_file() -> None:
    """The downloaded app has no terminal, so keep a log beside the data."""
    log_to_file(get_home(), "station-studio")


def _mac_app_itself() -> bool:
    """The downloaded Mac app (not its helper): Station Studio's window,
    while the helper beside it runs Station Studio."""
    return selfupdate.bundled() and sys.platform == "darwin" and Path(sys.executable).name != selfupdate.MAC_HELPER


def _own_mac_window(base: str) -> int:
    from station_studio import macwindow  # needs PyObjC, which only the Mac app carries
    from station_studio.window import mac_app_bundle

    return macwindow.run(base, quit_server=lambda: quit_instance(base), bundle=mac_app_bundle(),
                         appearance=appsettings.load(get_home())["appearance"])


def _offer_move(base: str) -> bool:
    """Opened from the disk image or Downloads: offer to move into
    Applications (station_appkit.macmove). True when it's moving, and
    opens again from there once this has quit."""
    from station_studio.appinfo import APP
    from station_studio.window import mac_app_bundle

    return macmove.offer(APP, mac_app_bundle(), quit_running=lambda: running_instance(base) and quit_instance(base))


def _helper() -> bool:
    """The Mac app's helper, which runs Station Studio for the app: the
    app that started it says why, if it couldn't start."""
    return selfupdate.bundled() and sys.platform == "darwin" and Path(sys.executable).name == selfupdate.MAC_HELPER


def _couldnt_start(reason: str) -> int:
    """Say why Station Studio can't start (in a dialog in the downloaded
    app; a helper leaves it for the app that started it). Returns 1."""
    home = get_home()
    return startfail.fail(home, "Station Studio", reason, home / "station-studio.log", helper=_helper())


def _start_mac_helper(port: int, base: str) -> int:
    """Start the helper and wait for Station Studio to answer: 0 once it
    does, 1 (having said why) if it stops first or doesn't in time."""
    helper = Path(sys.executable).with_name(selfupdate.MAC_HELPER)
    startfail.clear(get_home())
    proc = subprocess.Popen([str(helper), "--no-browser", "--port", str(port)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    # Generous: the first start of a newly downloaded app is slow while
    # macOS checks it, more so on older Macs.
    if startfail.wait_for_helper(lambda: running_instance(base) is not None, proc, 90):
        return 0
    return _couldnt_start(startfail.take(get_home()) or "It didn't answer within 90 seconds of starting.")


class DesktopState:
    """What the app's own routes need: how to stop the server, the
    updater and the newest version known."""

    def __init__(self, port: int, stop, kind: str | None = None, cache: Path | None = None,
                 fetch_latest=None, home: Path | None = None, login: appsettings.Login | None = None,
                 browser: str | None | bool = False) -> None:
        self.port = port
        self._stop = stop
        self.kind = kind if kind is not None else selfupdate.install_kind()
        self.home = home or get_home()
        self.cache = cache or self.home / "update-check.json"
        self._fetch_latest = fetch_latest
        self.latest: str | None = None
        self.login = login or appsettings.Login()
        if browser is False:
            from station_studio.window import browser_name, find_browser
            browser = browser_name(find_browser())
        self.browser = browser
        from station_studio.window import mac_app_bundle
        # the downloaded Mac app, whose own window shows Station Studio instead
        bundle = mac_app_bundle()
        self.mac_app = bundle is not None
        # Run from its disk image: Move to Applications in place of Update now.
        self.move_first = bundle is not None and macmove.cannot_update_here(bundle)
        self.updater = selfupdate.Updater(self.quit, port=port, kind=self.kind or "none")

    def quit(self) -> None:
        # A moment's grace so the request that asked gets its answer.
        timer = threading.Timer(0.3, self._stop)
        timer.daemon = True
        timer.start()

    def settings(self) -> dict:
        return appsettings.load(self.home)

    def change(self, own_window: bool | None = None, check_updates: bool | None = None,
               login: bool | None = None) -> None:
        if login is not None:
            self.login.set(login)
        appsettings.save(self.home, {"own_window": own_window, "check_updates": check_updates})
        if check_updates is False:
            self.latest = None  # no more notices until checked by hand

    def check_for_updates(self, force: bool = False) -> str | None:
        # Checking by hand (force) works even with the daily look turned off.
        if not self.kind or not (force or self.settings()["check_updates"]):
            return None
        self.latest = updates.latest_version(self.cache, fetch=self._fetch_latest, force=force)
        return self.latest

    def keep_checking(self) -> None:
        def loop() -> None:
            while True:
                try:
                    self.check_for_updates()
                except Exception:  # never take the app down over a version check
                    logger.exception("Version check failed")
                time.sleep(60 * 60)  # the cache keeps it to once a day
        threading.Thread(target=loop, name="update-check", daemon=True).start()

    def state(self) -> dict:
        newer = self.latest if updates.is_newer(self.latest, __version__) else None
        return {
            "service": "station-studio",
            "app": True,
            "version": __version__,
            "kind": self.kind,
            "can_update": self.kind in ("mac", "windows"),
            "latest": newer,
            # What the releases since this one change (Update now's What's new).
            "latest_notes": updates.notes_since(self.cache, newer),
            "release_page": selfupdate.release_page(newer) if newer else None,
            "update": self.updater.status(),
            "home": str(self.home),
            "settings": self.settings(),
            "login": self.login.enabled(),
            "browser": self.browser,
            "mac_app": self.mac_app,
            "move_first": self.move_first,
            # What shows files on this computer ("Show in Finder").
            "file_manager": file_manager(),
        }


class UpdateRequest(BaseModel):
    version: str


class RevealRequest(BaseModel):
    path: str


class SettingsRequest(BaseModel):
    own_window: bool | None = None
    check_updates: bool | None = None
    login: bool | None = None


def attach_routes(app, desk: DesktopState) -> None:
    """Add /api/app (state), /api/app/update, /api/app/settings,
    /api/app/check, /api/app/window, /api/app/reveal and /api/app/quit to
    the FastAPI app, ahead of the page's catch-all route."""
    from fastapi import Depends
    from sqlalchemy.orm import Session

    from api.deps import get_db
    from engine.exporter import resolve_output_dir
    from station_studio.backup import BackupError, backups_folder

    router = APIRouter(tags=["app"])

    def guard(request: Request) -> None:
        if request.headers.get(API_HEADER) != "1":
            raise HTTPException(403, "Missing the Station Studio header")
        host = (request.headers.get("host") or "").lower()
        if host not in (f"127.0.0.1:{desk.port}", f"localhost:{desk.port}"):
            raise HTTPException(403, "Only from this computer")

    @router.get("/api/app")
    def app_state() -> dict:
        return desk.state()

    @router.post("/api/app/update")
    def app_update(body: UpdateRequest, request: Request) -> dict:
        guard(request)
        try:
            desk.updater.start(body.version)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return desk.state()

    @router.post("/api/app/settings")
    def app_settings(body: SettingsRequest, request: Request) -> dict:
        guard(request)
        try:
            desk.change(body.own_window, body.check_updates, body.login)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, f"Couldn't change that: {exc}") from exc
        return desk.state()

    @router.post("/api/app/reveal")
    def app_reveal(body: RevealRequest, request: Request, db: Session = Depends(get_db)) -> dict:
        """Show an exported file (or the exports folder) in Finder, File
        Explorer or the file manager; or a backup Studio kept (backups/,
        as before a restore). Only what's in those folders."""
        guard(request)
        folder = resolve_output_dir(db)
        target = Path(body.path).expanduser().resolve()
        try:
            kept = backups_folder().resolve()
        except BackupError:
            kept = None
        if kept is not None and target.is_relative_to(kept):
            pass
        elif target != folder and not target.is_relative_to(folder):
            raise HTTPException(403, "Only files in the exports folder")
        elif target == folder:
            folder.mkdir(parents=True, exist_ok=True)  # nothing exported yet
        try:
            reveal(target)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Couldn't show it: {exc}") from exc
        return {"ok": True}

    @router.post("/api/app/check")
    def app_check(request: Request) -> dict:
        guard(request)
        desk.check_for_updates(force=True)
        return desk.state()

    @router.post("/api/app/window")
    def app_window(request: Request) -> dict:
        # A browser window asking for the Mac app's own window.
        guard(request)
        if not desk.mac_app:
            raise HTTPException(409, "Only the Mac app has a window of its own")
        threading.Thread(target=open_browser, args=(f"http://127.0.0.1:{desk.port}/",), daemon=True).start()
        return {"ok": True}

    @router.post("/api/app/quit")
    def app_quit(request: Request) -> dict:
        guard(request)
        logger.info("Quit from the page")
        desk.quit()
        return {"ok": True}

    # Ahead of everything else: the page's catch-all would answer first.
    app.router.routes[0:0] = list(router.routes)


def serve(port: int, show: bool) -> int:
    from station_studio.bootstrap import bootstrap

    from station_studio.bootstrap import CopyBeforeUpdateError

    # bootstrap() also points exports at the data folder's exports/, not
    # wherever the app happened to start ("/" on a Mac, the install folder
    # on Windows).
    try:
        home = bootstrap(echo=logger.info).home
    except CopyBeforeUpdateError as exc:  # says what to do itself
        return _couldnt_start(str(exc))
    except Exception as exc:
        logger.exception("Couldn't get Station Studio's data ready")
        return _couldnt_start(f"It couldn't get its data ready to use: {exc}")
    os.chdir(home)

    import uvicorn

    from api.main import app

    base = f"http://127.0.0.1:{port}/"
    # Plain-Python choices throughout, so the downloaded app needs no
    # optional speedups; workers=1 as for `serve` (see cli.py).
    config = uvicorn.Config(app, host="127.0.0.1", port=port, workers=1, loop="asyncio", http="h11",
                            ws="none", log_config=None, access_log=False)
    server = uvicorn.Server(config)

    def stop() -> None:
        server.should_exit = True

    desk = DesktopState(port, stop)
    attach_routes(app, desk)
    desk.keep_checking()
    if selfupdate.bundled():
        # Start at login made by a copy since moved (or another install)
        # would start that one: point it at this app.
        try:
            if desk.login.refresh():
                logger.info("Start at login now starts this Station Studio")
        except Exception:  # never stop the app over it
            logger.exception("Couldn't bring start at login up to date")

    if show:
        def show_when_ready() -> None:
            if wait_for(base, 60):
                open_browser(base)
        threading.Thread(target=show_when_ready, name="open-browser", daemon=True).start()

    logger.info("Station Studio %s on %s (data in %s)", __version__, base, get_home())
    print(f"Station Studio {__version__} on {base}  (Ctrl+C, or Quit on the page, to stop)")
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    except SystemExit as exc:  # uvicorn exits when it can't listen
        if exc.code:
            return _couldnt_start(f"It couldn't take port {port}: something else may be using it. Quit "
                                  "whatever that is (or restart the computer), then open Station Studio again.")
        return 0
    return 0


def link_opens_window(link: str) -> bool:
    """Whether a station-studio: link asks for the window (…://open)."""
    rest = link.split(":", 1)[1] if ":" in link else ""
    return rest.strip("/").split("/")[0].split("?")[0].lower() == "open"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="station-studio app",
        description="Open Station Studio in the browser, starting it if it isn't running.",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to use (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    parser.add_argument("--version", action="version", version=f"station-studio {__version__}")
    if argv is None:
        argv = sys.argv[1:]
    # Older macOS hands the app a process id.
    argv = [a for a in argv if not a.startswith("-psn_")]
    links = [a for a in argv if a.lower().startswith(f"{URL_SCHEME}:")]
    if links:
        argv = [a for a in argv if a not in links]
        if not all(link_opens_window(a) for a in links):
            argv.append("--no-browser")
    args = parser.parse_args(argv)

    if selfupdate.bundled():
        _log_to_file()
    elif not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(message)s")

    base = f"http://127.0.0.1:{args.port}/"
    show = not args.no_browser
    if _mac_app_itself() and show and _offer_move(base):
        return 0
    state = running_instance(base)
    if state and selfupdate.bundled() and outdated(state):
        logger.info("Replacing the older Station Studio %s running on %s", state.get("version"), base)
        if quit_instance(base):
            state = None
    if _mac_app_itself() and show and own_window():
        # The Mac app is Station Studio's window: Station Studio runs in
        # its helper (started now if need be), and this shows it until Quit.
        if state is None and _start_mac_helper(args.port, base):
            return 1
        return _own_mac_window(base)

    if state:
        if not state.get("app"):
            logger.info("A Station Studio started another way (serve or Docker) is already on %s", base)
        print(f"Station Studio is already running on {base}")
        if show:
            open_browser(base)
        return 0

    if _mac_app_itself():
        if _start_mac_helper(args.port, base):
            return 1
        if show:
            open_browser(base)
        return 0

    if not port_free(args.port):
        # Two clicks at once: the other copy won the port, so show that one.
        if wait_for(base, 10):
            if show:
                open_browser(base)
            return 0
        return _couldnt_start(f"Something else is using port {args.port}, which Station Studio needs. Quit "
                              "whatever that is (or restart the computer), then open Station Studio again.")

    return serve(args.port, show)


def run(argv: list[str] | None = None) -> int:
    """main(), with anything unexpected written to the log and, in the
    downloaded app (which has no terminal), said in a dialog."""
    try:
        return main(argv)
    except Exception as exc:
        logger.exception("Station Studio stopped with an error")
        if not selfupdate.bundled():
            raise
        return _couldnt_start(f"Something went wrong as it started: {exc}")


if __name__ == "__main__":
    sys.exit(run())
