"""`station-server` command: the app, or put one playlist on air directly.

    station-server                      # the app: stations, on air, play log
    station-server play week-12.xml --to shoutcast://my.server:8000
    station-server play week-12.xml --to icecast://source@my.server:8000/radio
    station-server play week-12.xml --to test.mp3        # record instead

The password comes from --password or $STATION_SERVER_PASSWORD (or the
URL). Ctrl+C stops. Type `s` and Enter to skip the playing track.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

# Imported first thing: as it loads it reads (and takes out of the
# environment) whether the app that started this one waits to say why.
from station_appkit import startfail
from station_server import __version__
from station_server.audio import FfmpegMissing, find_ffmpeg, has_mp3_encoder
from station_server.channel import Channel
from station_server.playlist import PlaylistError, load_queue
from station_server.senders import SenderError, StreamInfo, sender_from_url
from station_server.web import DEFAULT_PORT

PASSWORD_ENV = "STATION_SERVER_PASSWORD"
# station-server://start starts Station Server without opening a window:
# the window asking (the installed app opened from the Dock while Station
# Server wasn't running, see static/offline.js) is already open. The Mac
# app registers it in its Info.plist, the Windows setup in the registry.
# station-server://open starts it as clicking its icon does, window and all
# (or shows the window of the copy already running): how the other two
# apps' Help opens it ("The other Station apps").
URL_SCHEME = "station-server"
UPDATE_CHECK_EVERY = 60 * 60  # looks hourly; GitHub is asked at most daily


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="station-server", description="Broadcast station-studio playlists.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command")

    app = sub.add_parser("app", help="run the app and open its window (the default)")
    app.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"local port for the page (default {DEFAULT_PORT})")
    app.add_argument("--no-window", action="store_true", help="don't open the window")
    app.add_argument("-v", "--verbose", action="store_true")

    sub.add_parser("remove-login", help="stop starting Station Server at login (the uninstaller runs this)")

    play = sub.add_parser("play", help="play a playlist to a server (or an MP3 file)")
    play.add_argument("xml", type=Path, help="station-studio export or iTunes XML")
    play.add_argument("--to", required=True, metavar="URL",
                      help="shoutcast://host:port[?sid=N], icecast://[user@]host:port/mount, or an .mp3 path")
    play.add_argument("--password", help=f"source password (default: ${PASSWORD_ENV}, or from --to)")
    play.add_argument("--playlist", help="which playlist, when the XML has several")
    play.add_argument("--music-folder", action="append", default=[], metavar="DIR",
                      help="where to look for tracks that have moved (repeatable)")
    play.add_argument("--remap", action="append", default=[], metavar="FROM=TO",
                      help="rewrite a path prefix, e.g. '/Users/rob/Music=D:/Music' (repeatable)")
    play.add_argument("--start", type=int, default=1, metavar="N", help="start at track N (default 1)")
    play.add_argument("--once", action="store_true", help="stop at the end instead of starting again")
    play.add_argument("--bitrate", type=int, default=128, help="MP3 bitrate in kbps (default 128)")
    play.add_argument("--no-level", action="store_true", help="turn off volume levelling")
    play.add_argument("--name", help="station name shown by the server (default: the playlist name)")
    play.add_argument("--genre", default="", help="station genre shown by the server")
    play.add_argument("--url", default="", help="station website shown by the server")
    play.add_argument("--public", action="store_true", help="ask the server to list the station in its directory")
    play.add_argument("--ffmpeg", help="path to ffmpeg (default: $STATION_SERVER_FFMPEG, then PATH)")
    play.add_argument("-v", "--verbose", action="store_true")

    check = sub.add_parser("check", help="check ffmpeg and read a playlist without broadcasting")
    check.add_argument("xml", type=Path, nargs="?")
    check.add_argument("--playlist")
    check.add_argument("--music-folder", action="append", default=[], metavar="DIR")
    check.add_argument("--remap", action="append", default=[], metavar="FROM=TO")
    check.add_argument("--ffmpeg")
    return p


def _remaps(pairs: list[str]) -> list[dict]:
    out = []
    for pair in pairs:
        src, sep, dst = pair.partition("=")
        if not sep or not src or not dst:
            raise SystemExit(f"--remap needs FROM=TO, got {pair!r}")
        out.append({"from": src, "to": dst})
    return out


def _ffmpeg(explicit: str | None) -> str:
    try:
        ffmpeg = find_ffmpeg(explicit)
    except FfmpegMissing as exc:
        raise SystemExit(str(exc))
    if not has_mp3_encoder(ffmpeg):
        raise SystemExit(f"{ffmpeg} has no MP3 encoder (libmp3lame); install a full ffmpeg build")
    return ffmpeg


def _queue(args):
    try:
        return load_queue(args.xml, args.music_folder, _remaps(args.remap), args.playlist)
    except PlaylistError as exc:
        raise SystemExit(str(exc))


def _report(queue) -> None:
    print(f'"{queue.name}": {len(queue.tracks)} tracks to play', end="")
    if queue.missing:
        print(f", {len(queue.missing)} missing (skipped):")
        for t in queue.missing[:20]:
            print(f"  - {t.artist + ' - ' if t.artist else ''}{t.name}  [{t.location}]")
        if len(queue.missing) > 20:
            print(f"  ...and {len(queue.missing) - 20} more")
    else:
        print()


def _check(args) -> int:
    ffmpeg = _ffmpeg(args.ffmpeg)
    print(f"ffmpeg: {ffmpeg} (MP3 encoder found)")
    if args.xml:
        _report(_queue(args))
    return 0


def _keyboard(channel: Channel) -> None:
    """`s` + Enter skips; end of input is ignored (running in the background)."""
    for line in sys.stdin:
        if line.strip().lower() in ("s", "skip"):
            channel.skip()


def _play(args) -> int:
    ffmpeg = _ffmpeg(args.ffmpeg)
    queue = _queue(args)
    _report(queue)
    info = StreamInfo(
        name=args.name or queue.name, genre=args.genre, url=args.url,
        public=args.public, bitrate=args.bitrate,
    )
    try:
        sender = sender_from_url(args.to, info, args.password or os.environ.get(PASSWORD_ENV) or None)
        sender.connect()
    except ValueError as exc:
        raise SystemExit(str(exc))
    except (SenderError, OSError) as exc:
        raise SystemExit(f"Couldn't connect to {args.to}: {exc}")
    print(f"On air to {sender.describe}. Ctrl+C stops; s + Enter skips.")

    channel = Channel(
        queue, sender, ffmpeg, bitrate=args.bitrate, loop=not args.once,
        start=max(args.start, 1) - 1, level=not args.no_level,
    )
    signal.signal(signal.SIGINT, lambda *_: channel.stop())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: channel.stop())
    if sys.stdin and sys.stdin.isatty():
        threading.Thread(target=_keyboard, args=(channel,), daemon=True).start()
    try:
        channel.run()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        sender.close()
    return 0


def _running_state(port: int) -> dict | None:
    """What the Station Server answering on `port` says of itself, or None."""
    import json
    from station_server.httperrors import urlopen
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2) as resp:
            state = json.loads(resp.read())
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) and "stations" in state else None


def _running(port: int) -> bool:
    """Whether Station Server already answers on `port`."""
    return _running_state(port) is not None


def _replace_older(port: int, url: str) -> None:
    """An older Station Server still running (started at login, or left
    from before the new app was dragged in) makes way for this one; its
    stations go back on air when this one starts."""
    import time
    from station_server.updates import is_newer
    state = _running_state(port)
    if not state or not is_newer(__version__, str(state.get("version", ""))):
        return
    logging.info("Replacing the older Station Server %s running on %s", state.get("version"), url)
    try:
        _quit_server(url)
    except OSError as exc:
        logging.warning("Could not ask the older Station Server to quit: %s", exc)
        return
    end = time.time() + 15
    while _running(port) and time.time() < end:
        time.sleep(0.3)


def _log_to_file(home: Path) -> None:
    """The downloaded app and the login start have no terminal: keep a log."""
    from station_appkit.applog import log_to_file
    log_to_file(home, "station-server")


def _couldnt_start(home: Path, reason: str) -> int:
    """Say why Station Server can't start (in a dialog in the downloaded
    app); its helper leaves it for the app that started it, when that's
    waiting for it. Started with no window (at login, or by Update now),
    nobody's waiting: it says why itself, and, as start at login on a Mac
    tries again every 30 seconds, the same reason once an hour. Returns 1."""
    from station_server.desktop import CHILD_ENV
    return startfail.fail(home, "Station Server", reason, home / "station-server.log",
                          quiet_repeats=bool(os.environ.get(CHILD_ENV)))


def _hand_over(port: int, url: str, home: Path) -> int:
    """The Mac app itself starts its helper, which runs Station Server, so
    the stations stay on air with the window closed (and the app quit,
    when the window is turned off). If it can't start, says why."""
    import subprocess
    from station_server.desktop import CHILD_ENV, app_executable
    if not _running(port):
        startfail.clear(home)
        proc = subprocess.Popen([str(app_executable()), "app", "--no-window", "--port", str(port)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True,
                                env={**os.environ, CHILD_ENV: "1", "PYINSTALLER_RESET_ENVIRONMENT": "1",
                                     **startfail.waiting_env()})
        # The first start of a new download is slow while macOS checks it;
        # said at once if the helper stops.
        if not startfail.wait_for_helper(lambda: _running(port), proc, 90, step=0.5):
            startfail.tell("Station Server", startfail.why_not(home, proc, "90 seconds"), home / "station-server.log")
            return 1
    return 0


def _quit_server(url: str) -> None:
    import urllib.request
    from station_server.web import API_HEADER
    req = urllib.request.Request(url + "api/quit", data=b"{}", method="POST",
                                 headers={API_HEADER: "1", "Content-Type": "application/json"})
    from station_server.httperrors import closing_errors
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with closing_errors(opener.open)(req, timeout=5):
        pass


def _offer_move(port: int, url: str) -> bool:
    """Opened from the disk image or Downloads: offer to move into
    Applications (station_appkit.macmove). True when it's moving, and
    opens again from there once this has quit."""
    import time
    from station_appkit import macmove
    from station_server.appinfo import APP
    from station_server.window import mac_app_bundle

    def quit_running() -> None:
        if not _running(port):
            return
        _quit_server(url)
        end = time.time() + 30
        while _running(port) and time.time() < end:
            time.sleep(0.25)

    return macmove.offer(APP, mac_app_bundle(), quit_running=quit_running)


def _saved_appearance(home: Path | None = None) -> str | None:
    """Settings › General › Appearance as last saved, for the Mac window to
    open in (None when there's none: theme.js's default)."""
    import json

    from station_server.config import APPEARANCES, get_home
    try:
        choice = json.loads(((home or get_home()) / "config.json").read_text(encoding="utf-8")).get("appearance")
    except (OSError, ValueError, AttributeError):
        return None
    return choice if choice in APPEARANCES else None


def _own_mac_window(url: str) -> int:
    """The Mac app is Station Server's window until Quit."""
    from station_server import macwindow  # needs PyObjC, which only the Mac app carries
    from station_server.window import mac_app_bundle
    return macwindow.run(url, quit_server=lambda: _quit_server(url), bundle=mac_app_bundle(),
                         appearance=_saved_appearance())


def _watch_for_updates(app, every: float = UPDATE_CHECK_EVERY, wait=None) -> None:
    """Keep the new-version notice current while Station Server runs
    (a station computer can run for weeks)."""
    wait = wait or threading.Event().wait
    while True:
        try:
            app.check_for_updates()
        except Exception:  # never let the check stop Station Server
            logging.exception("Checking for a new version failed")
        if wait(every):
            return


def _app(args) -> int:
    from station_server.config import ConfigStore
    from station_server.desktop import CHILD_ENV, app_executable, bundled
    from station_server.onair import ServerApp
    from station_server.web import make_server
    from station_server.window import open_ui

    url = f"http://127.0.0.1:{args.port}/"
    store = ConfigStore()
    if bundled() or os.environ.get(CHILD_ENV):
        _log_to_file(store.home)
    if (bundled() and sys.platform == "darwin" and app_executable() != Path(sys.executable)
            and not args.no_window and _offer_move(args.port, url)):
        return 0
    if bundled():
        _replace_older(args.port, url)
    if bundled():
        # Start at login made by an older version (0.16.4 to 0.16.6 started
        # the Mac app, not its helper) or by a copy since moved: written
        # again to start this one, as Station Player and Studio do.
        from station_server.desktop import Login
        try:
            Login().refresh()
        except Exception:  # never stop it going on air over this
            logging.getLogger(__name__).exception("Couldn't bring start at login up to date")
    if bundled() and sys.platform == "darwin" and app_executable() != Path(sys.executable):
        code = _hand_over(args.port, url, store.home)
        if code == 0 and not args.no_window:
            if store.config.open_window:
                return _own_mac_window(url)
            open_ui(url, store.home, False)  # a browser tab
        return code
    if _running(args.port):  # opened again: just show the window
        if not args.no_window:
            open_ui(url, store.home, store.config.open_window)
        return 0
    app = ServerApp(store)
    try:
        server = make_server(app, port=args.port)
    except OSError as exc:
        return _couldnt_start(store.home, f"Something else is using port {args.port}, which Station Server needs "
                                          f"({exc}). Quit whatever that is (or restart the computer), then open "
                                          "Station Server again (or, from a terminal, try --port).")
    app.resume()
    logging.info("Station Server %s at %s", __version__, url)
    print(f"Station Server {__version__} at {url}  (Ctrl+C quits)")

    def stop(*_):
        threading.Thread(target=lambda: (app.shutdown(), server.shutdown()), daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=_watch_for_updates, args=(app,), name="update-check", daemon=True).start()
    if not args.no_window:
        threading.Timer(0.3, open_ui, args=(url, store.home, store.config.open_window)).start()
    server.serve_forever()
    return 0


def _link_opens_window(link: str) -> bool:
    """Whether a station-server: link asks for the window (…://open)."""
    rest = link.split(":", 1)[1] if ":" in link else ""
    return rest.strip("/").split("/")[0].split("?")[0].lower() == "open"


def _from_link(argv: list[str]) -> list[str]:
    """Opened through a station-server: link (or by an older macOS, with a
    process id): station-server://open starts the app as its icon does;
    any other (…://start) in the background, with no window."""
    argv = [a for a in argv if not a.startswith("-psn_")]
    links = [a for a in argv if a.lower().startswith(f"{URL_SCHEME}:")]
    if links:
        argv = ["app"] if all(_link_opens_window(a) for a in links) else ["app", "--no-window"]
    return argv


def main(argv: list[str] | None = None) -> int:
    argv = _from_link(sys.argv[1:] if argv is None else argv)
    args = _parser().parse_args(argv)
    if args.command is None:
        args = _parser().parse_args(["app", *(argv or [])])
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO,
        format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
    )
    if args.command == "remove-login":
        from station_server.desktop import Login
        Login().set(False)
        return 0
    if args.command == "check":
        return _check(args)
    if args.command == "app":
        return _app_saying_why(args)
    return _play(args)


def _app_saying_why(args) -> int:
    """_app(), with anything unexpected as it starts logged and, in the
    downloaded app (which has no terminal), said in a dialog."""
    try:
        return _app(args)
    except Exception as exc:
        logging.exception("Station Server stopped with an error")
        from station_server.config import get_home
        from station_server.desktop import bundled
        if not bundled():
            raise
        return _couldnt_start(get_home(), startfail.unexpected(exc))


if __name__ == "__main__":
    sys.exit(main())
