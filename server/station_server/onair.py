"""The running app: every station's channel, started, stopped and watched.

`ServerApp` is what the web page talks to. Each station gets a
`StationRunner`, which owns its channel and sender in a background thread,
keeps the play log, and checks once a minute for a newer week's playlist,
switching to it at the end of the playing track.

Nobody may be watching, so a station looks after itself: if the server
can't be reached, the playlist's drive isn't there yet (after a power
cut, say) or the broadcast fails, it keeps trying again, and while any
station is on air the computer is kept from sleeping.
"""
from __future__ import annotations

import json
import logging
import random
import re
import shutil
import socket
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from station_appkit import backup as kit
from station_appkit import macmove
from station_appkit import report as problem_report
from station_player.library import AUDIO_EXTENSIONS, Track
from station_player.logos import LogoStore
from station_player.playlog import PlayLog
from station_player.tags import read_tags

from station_server import __version__, alerts, selfupdate, updates
from station_server.analysis import Analyser
from station_server.audio import FfmpegMissing, find_ffmpeg, has_mp3_encoder
from station_server.awake import KeepAwake
from station_server.channel import Channel, NowPlaying
from station_server import netcheck, upnp
from station_server.config import (Config, ConfigStore, Station, address_password, clean_alerts, clean_appearance,
                                   clean_port, clean_station, newest_week, same_server, serve_max, serve_port,
                                   with_serve_max)
from station_server.desktop import Login, bundled
from station_server.listen import Listeners, Tap
from station_server.live import LiveInput, LiveSource, lan_addresses, port_free
from station_server.playlist import PlaylistError, Queue, load_queue
from station_server.schedule import Show, WeekStart, plan, position, step_seconds, track_seconds, where_now
from station_server.sources import music_places, shown, weeks_source
from station_server.senders import (IN_USE, Alongside, Both, InUse, SenderError, ServeSender, StreamInfo, sender_from_url,
                                    someone_sending)
from station_server.weeks import WeekPicker
from station_server.window import mac_app_bundle

logger = logging.getLogger(__name__)

WATCH_SECONDS = 60.0
# A show's or the fallback's folder plays at most this many files.
MAX_FOLDER_TRACKS = 5000
# How often the server is asked how many are listening.
COUNT_SECONDS = 60.0
# Going on air again after a problem: first after this many seconds, then
# twice as long each time it fails again, up to the most.
RETRY_SECONDS = 15.0
RETRY_MOST_SECONDS = 120.0
# After End live show, the presenter's encoder can't reconnect for this long.
END_LIVE_BLOCK_SECONDS = 120.0
# A presenter who connects but sends no audio for this long is let go.
LIVE_FIRST_AUDIO_SECONDS = 15.0


def playlist_file(station: Station, weeks: WeekPicker | None = None, remember: bool = True,
                  ) -> tuple[Path, tuple[Path, datetime] | None]:
    """The XML to play: the file named, or this week's from the folder
    (see weeks.py), and the week waiting to go on next, if any."""
    if not station.playlist:
        raise PlaylistError("Choose the station's playlist first")
    p = Path(station.playlist).expanduser()
    if p.is_dir():
        if weeks is not None:
            found, upcoming = weeks.pick(station.id, p, WeekStart.parse(station.week_start), remember=remember)
            if found is not None:
                return found, upcoming
        found = newest_week(p)
        if found is None:
            raise PlaylistError(f"No exported playlists in {p}")
        return found, None
    if not p.exists():
        raise PlaylistError(f"Playlist not found: {p}")
    return p, None


def show_queue(show: Show, station: Station) -> Queue:
    """What a show plays: one recording, a playlist, or a folder of
    recordings in name order."""
    return source_queue(show.name, show.source, station, f"show-{show.id}")


def source_queue(name: str, source: str, station: Station, key: str) -> Queue:
    """One recording, a playlist, or a folder of recordings in name order
    (including those in folders inside it, like Artist/Album), as a queue
    (a show, or the fallback)."""
    p = Path(source).expanduser()
    if p.is_dir():
        # Not hidden files: a Mac leaves "._song.mp3" beside each song on some drives.
        files = sorted((f for f in p.rglob("*") if f.suffix.lower() in AUDIO_EXTENSIONS and f.is_file()
                        and not any(part.startswith(".") for part in f.relative_to(p).parts)),
                       key=lambda f: [part.lower() for part in f.relative_to(p).parts])[:MAX_FOLDER_TRACKS]
    elif p.suffix.lower() in AUDIO_EXTENSIONS and p.is_file():
        files = [p]
    elif p.is_file():
        queue = load_queue(p, station.music_folders, station.remaps)
        return Queue(name, queue.tracks, queue.missing)
    else:
        raise PlaylistError(f"{name}: {p} isn't there")
    tracks = []
    for i, f in enumerate(files):
        tags = read_tags(f)
        tracks.append(Track(id=f"{key}-{i}", name=tags.title or f.stem, artist=tags.artist,
                            album=tags.album or name, duration_ms=tags.duration_ms, path=f, location=f))
    if not tracks:
        raise PlaylistError(f"{name}: no recordings in {p}")
    return Queue(name, tracks)


class JingleBag:
    """The station's jingles, each played once, in a shuffled order, before
    any plays again. The folder is looked at again each time round, and
    each jingle is measured (`measure`: Analyser.want) to level it with
    the songs."""

    def __init__(self, station: Station, shuffle=random.shuffle, measure=None) -> None:
        self.station = station
        self._shuffle = shuffle
        self._measure = measure
        self._bag: list[Track] = []
        self._last: Track | None = None
        self.seconds = 0.0  # how long a jingle lasts, on average

    def load(self) -> list[Track]:
        tracks = source_queue("Jingles", self.station.jingles, self.station, "jingle").tracks
        if self._measure:
            self._measure(tracks)
        self.seconds = sum(track_seconds(t) for t in tracks) / len(tracks)
        return tracks

    def __call__(self) -> Track | None:
        if not self._bag:
            try:
                self._bag = list(self.load())
            except (PlaylistError, OSError) as exc:
                logger.warning("%s: no jingles: %s", self.station.name, exc)
                return None
            self._shuffle(self._bag)
            # Not the same one twice running, across the shuffle.
            if len(self._bag) > 1 and self._last is not None and self._bag[-1].path == self._last.path:
                self._bag.insert(0, self._bag.pop())
        self._last = self._bag.pop()
        return self._last


def _local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts).astimezone()


def _playlist_info(q: Queue) -> dict:
    return {
        "name": q.name, "tracks": len(q.tracks),
        "missing": [{"title": t.name, "artist": t.artist, "location": str(t.location or "")}
                    for t in q.missing[:50]],
        "missing_count": len(q.missing),
        "hours": round(sum(track_seconds(t) for t in q.tracks) / 3600, 1),
    }


class StationRunner:
    """One station, on air or not."""

    def __init__(self, station: Station, ffmpeg: str | None, log_dir: Path,
                 weeks: WeekPicker | None = None, awake: KeepAwake | None = None,
                 analyser: Analyser | None = None) -> None:
        self.station = station
        self.ffmpeg = ffmpeg
        self.playlog = PlayLog(log_dir / f"{station.id}.jsonl")
        self.recordings_root = log_dir.parent / "recordings"
        self.weeks = weeks
        self.awake = awake
        self.analyser = analyser
        self.state = "off"  # off | starting | on | waiting (to try again) | stopping | error
        self.error: str | None = None
        self.retry_at: float | None = None  # when it tries again, as time.time()
        self.fallback_queue: Queue | None = None  # on air with the fallback: the playlist can't be read
        self.upcoming: tuple[Path, datetime] | None = None  # the next week and when it goes on
        self.channel: Channel | None = None
        self.sender = None
        self.also = None  # the second server (Alongside), while on air with one
        self.logos: LogoStore | None = None  # where the station's logo is kept (set by ServerApp)
        # Station Server's folder of the weeks Station Studio sends (set by ServerApp).
        self.studio_weeks: Path | None = None
        self._places: tuple[Queue | None, dict | None] = (None, None)  # music_places, per playlist loaded
        # source()'s look at the playlist's folder: (what it depended on, when, what it found).
        self._source: tuple[tuple, float, dict | None] | None = None
        self.sent_as: tuple | None = None
        self.rehearsal = False  # on air to the test stream, not the live one
        self.listeners = Listeners()  # the page's Listen button
        self.audience: dict | None = None  # how many are listening, from the server
        self.queue: Queue | None = None
        self.xml: Path | None = None
        self._xml_mtime = 0.0
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        # The show on air: (show, when listeners heard it start, its length).
        self.show_on: tuple[Show, datetime, float] | None = None
        self._interrupted = 0  # the song a show cut into
        self._show_lengths: dict[str, tuple[tuple, float]] = {}  # source -> ((mtime, crossfade), seconds)
        self.jingles: JingleBag | None = None
        self.live_input: LiveInput | None = None  # presenters connect here, on air with live shows on
        self.live_error: str | None = None  # why it couldn't listen
        self._live_presenter = ""

    # ---- control --------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self.state in ("starting", "on", "waiting"):
                return
            self.state, self.error = "starting", None
            self._stopped.clear()
            self._thread = threading.Thread(target=self._run, name=f"station-{self.station.id}", daemon=True)
            self._thread.start()

    def stop(self, wait: float = 10.0) -> None:
        with self._lock:
            if self.state in ("off", "error"):
                self.state = "off"
                return
            self.state = "stopping"
            self._stopped.set()
            if self.channel:
                self.channel.stop()
            thread = self._thread
        if thread:
            thread.join(wait)
        self.state = "off"

    def skip(self) -> None:
        if self.channel:
            self.channel.skip()

    # ---- the station thread ---------------------------------------------

    def _where(self, queue: Queue) -> tuple[int, float]:
        if self.station.start_mode != "clock" or queue is self.fallback_queue:
            return 0, 0.0
        return where_now(queue.tracks, WeekStart.parse(self.station.week_start), datetime.now().astimezone())

    def _resume(self, at: datetime, interrupted: int) -> tuple[int, float]:
        """Where the music comes back after a show ending at `at`: where the
        clock says, or (from the top) the song after the one interrupted."""
        if self.station.start_mode != "clock" or not self.queue:
            return interrupted + 1, 0.0
        return where_now(self.queue.tracks, WeekStart.parse(self.station.week_start), at)

    def shows(self) -> list[Show]:
        out = []
        for raw in self.station.shows:
            try:
                out.append(Show.parse(raw))
            except ValueError:
                continue
        return out

    def show_length(self, show: Show) -> float:
        """How long a show runs, remembered while its file is unchanged."""
        p = Path(show.source).expanduser()
        try:
            mtime = p.stat().st_mtime
        except OSError:
            return 0.0
        key = (mtime, self.station.crossfade)
        known = self._show_lengths.get(show.source)
        if known and known[0] == key:
            return known[1]
        try:
            length = sum(step_seconds(t) for t in self._show_queue(show).tracks)
        except (PlaylistError, OSError):
            length = 0.0
        self._show_lengths[show.source] = (key, length)
        return length

    def _show_queue(self, show: Show) -> Queue:
        """A show's queue, its tracks timed allowing for the crossfade (each
        one's end overlaps the next, or the music after the show)."""
        queue = show_queue(show, self.station)
        for t in queue.tracks:
            t.step_adjust = -self.station.crossfade
        return queue

    def _heard_now(self) -> datetime:
        """The time listeners are hearing: audio is sent a little ahead."""
        ahead = self.channel.pacer.ahead() if self.channel else 0.0
        return datetime.now().astimezone() + timedelta(seconds=ahead)

    def _after_show(self, interrupted: int):
        def after() -> tuple[Queue, int, float]:
            self.show_on = None
            index, offset = self._resume(self._heard_now(), interrupted)
            logger.info("%s: back to the music", self.station.name)
            return self.queue, index, offset
        return after

    def _show_now(self, now: datetime) -> tuple[Show, datetime, float] | None:
        """A show that should be on air at `now` (after a restart, say)."""
        best = None
        for show in self.shows():
            length = self.show_length(show)
            for at in show.starts(now - timedelta(seconds=length), now + timedelta(microseconds=1)):
                if best is None or at > best[1]:
                    best = (show, at, length)
        return best

    def _start_show(self, show: Show, at: datetime) -> None:
        try:
            queue = self._show_queue(show)
        except (PlaylistError, OSError) as exc:
            logger.warning("%s: couldn't play %s: %s", self.station.name, show.name, exc)
            return
        ch = self.channel
        if ch is not None and ch.live is not None:
            logger.info("%s: %s not played: a presenter is live", self.station.name, show.name)
            return
        interrupted = ch.now.index if ch and ch.now and not ch.in_show else 0
        logger.info("%s: %s %s", self.station.name, show.name, "now" if show.on_time else "after this song")
        self.show_on = (show, at, sum(step_seconds(t) for t in queue.tracks))
        self._interrupted = interrupted
        ch.insert(queue, self._after_show(interrupted), now=show.on_time)

    def _show_clock(self, done: threading.Event, joined: tuple[Show, datetime, float] | None = None) -> None:
        """Start each show at its time (allowing for the audio sent ahead)."""
        fired: set[tuple[str, str]] = {(joined[0].id, joined[1].isoformat())} if joined else set()
        last = self._heard_now()
        while not done.wait(0.2):
            heard = self._heard_now() + timedelta(seconds=0.1)
            for show in self.shows():
                for at in show.starts(last, heard):
                    key = (show.id, at.isoformat())
                    if key not in fired:
                        fired.add(key)
                        self._start_show(show, at)
            last = max(last, heard)

    def _load(self) -> Queue:
        xml, self.upcoming = playlist_file(self.station, self.weeks)
        queue = load_queue(xml, self.station.music_folders, self.station.remaps)
        self.xml, self._xml_mtime = xml, xml.stat().st_mtime
        self._step(queue)
        return queue

    def _step(self, queue: Queue) -> None:
        """Tell the clock how a crossfade and the jingles move each song on
        (schedule.step_seconds): each song's crossfade starts the next one
        early, and every few songs a jingle comes between."""
        st = self.station
        adjust = -st.crossfade
        if self.jingles is not None:
            try:
                if not self.jingles.seconds:
                    self.jingles.load()
                # A jingle shorter than the crossfade still takes the crossfade's time.
                adjust += max(self.jingles.seconds, st.crossfade) / st.jingle_every
            except (PlaylistError, OSError):
                pass
        for t in queue.tracks:
            track_seconds(t)  # learn lengths now, not while on air
            t.step_adjust = adjust

    def _run(self) -> None:
        """Go on air, and keep going back on air after any problem a retry
        can fix, until taken off air."""
        if self.awake:
            self.awake.hold()
        wait = RETRY_SECONDS
        try:
            while not self._stopped.is_set():
                began = time.monotonic()
                try:
                    self._broadcast()
                    return  # taken off air
                except (FfmpegMissing, ValueError) as exc:  # only the settings can fix these
                    self.state, self.error = "error", str(exc)
                    logger.warning("%s couldn't go on air: %s", self.station.name, exc)
                    return
                except (ConnectionError, TimeoutError, socket.gaierror) as exc:
                    problem = f"the server can't be reached ({exc.strerror or exc})"
                except (PlaylistError, SenderError, OSError) as exc:
                    problem = str(exc) or type(exc).__name__
                except Exception as exc:  # the encoder died, say
                    logger.exception("%s went off air", self.station.name)
                    problem = f"Went off air: {exc}"
                if self._stopped.is_set():
                    return
                if time.monotonic() - began > 10 * 60:  # it had been fine for a while
                    wait = RETRY_SECONDS
                logger.warning("%s: %s; trying again in %.0f s", self.station.name, problem, wait)
                self.state, self.error = "waiting", problem
                self.retry_at = time.time() + wait
                if self._stopped.wait(wait):
                    return
                wait = min(wait * 2, RETRY_MOST_SECONDS)
                self.state, self.retry_at = "starting", None
        finally:
            self.retry_at = None
            if self.state != "error":
                self.state = "off"
            if self.awake:
                self.awake.release()

    def _broadcast(self) -> None:
        """One go on air, until taken off air (returns) or a problem (raises)."""
        st = self.station
        self.channel = None
        if not self.ffmpeg:
            raise FfmpegMissing("ffmpeg isn't installed (see Help)")
        if not self.target:
            raise ValueError("Set the station's test stream first" if self.rehearsal
                             else "Set the station's server first")
        self.jingles = JingleBag(st, measure=self.analyser.want if self.analyser else None) if st.jingles else None
        try:
            self.queue = self._load()
            self.fallback_queue = None
        except PlaylistError as exc:
            # The playlist can't be read at all (its drive isn't there, say):
            # go on air with the fallback, and switch to the playlist when it
            # can be read (_watch).
            fallback = self._fallback()
            if fallback is None:
                raise
            logger.error("%s: %s; playing the fallback until it can be read", st.name, exc)
            self.queue = self.fallback_queue = fallback[0]
            self.xml = None
        info = StreamInfo(name=st.name, genre=st.genre, url=st.url, public=st.public, bitrate=st.bitrate,
                          logo=self.logo)
        password = (st.test_password or st.password) if self.rehearsal else st.password
        sender = sender_from_url(self.target, info, password or None)
        self.sent_as = self._stream_settings()
        try:
            sender.connect()
        except (SenderError, OSError) as exc:
            if someone_sending(sender):  # Winamp, say, still on the server
                raise InUse(IN_USE.format(server=sender.describe)) from exc
            raise
        self.also = None
        if st.also_server and not self.rehearsal:
            # The second server: it connects (and reconnects) by itself, and
            # can't hold up or take down the main broadcast.
            try:
                self.also = Alongside(sender_from_url(st.also_server, info, st.also_password or None))
                sender = Both(sender, self.also)
            except ValueError as exc:
                logger.warning("%s: not sending to the second server: %s", st.name, exc)
        self.sender = Tap(sender, self.listeners)
        done = threading.Event()  # this go on air is over: the helpers stop
        try:
            self._on_air(done)
        finally:
            done.set()
            self.sender.close()
            self.listeners.end()
            self.audience = None

    def _on_air(self, done: threading.Event) -> None:
        st = self.station
        index, offset = self._where(self.queue)
        if self.analyser:  # measure the tracks coming up first
            self.analyser.want(self.queue.tracks[index:] + self.queue.tracks[:index])
            index, offset = self._where(self.queue)  # with the lengths now known
        queue, after = self.queue, None
        self.show_on = None
        joining = self._show_now(datetime.now().astimezone())
        if joining:  # back on air part-way through a show
            show, at, length = joining
            try:
                queue = self._show_queue(show)
                elapsed = (datetime.now().astimezone() - at).total_seconds()
                index, offset = position([step_seconds(t) for t in queue.tracks], elapsed)
                after = self._after_show(0)
                self.show_on = joining
                logger.info("%s: joining %s part-way", st.name, show.name)
            except (PlaylistError, OSError) as exc:
                logger.warning("%s: couldn't play %s: %s", st.name, show.name, exc)
                queue = self.queue
        self.channel = Channel(
            queue, self.sender, self.ffmpeg, bitrate=st.bitrate, start=index, offset=offset,
            level=st.level, on_played=self._played, keep_going=True, after=after,
            fallback=self._fallback, crossfade=st.crossfade, jingle=self._jingle if self.jingles else None,
            jingle_every=st.jingle_every, jingle_title=st.name,
        )
        threading.Thread(target=self._watch, args=(done,), daemon=True).start()
        threading.Thread(target=self._show_clock, args=(done, self.show_on), daemon=True).start()
        threading.Thread(target=self._count, args=(done, self.sender), daemon=True).start()
        if self._stopped.is_set():  # taken off air while connecting
            self.channel.stop()
        self.state, self.error = "on", None
        logger.info("%s on air to %s", st.name, self.sender.describe)
        self._listen_live()
        try:
            self.channel.run()
        finally:
            if self.live_input:
                self.live_input.stop()
                self.live_input = None

    # ---- live shows -------------------------------------------------------

    def _listen_live(self) -> None:
        """With live shows on, listen for a presenter while on air."""
        st = self.station
        self.live_error = None
        if not st.live:
            return
        live = LiveInput(st.live_port, st.live_password, self.ffmpeg, on_source=self._go_live,
                         record_dir=self.recordings_folder() if st.record_live else None, level=st.live_level,
                         presenters={p["password"]: p["name"] for p in st.presenters})
        try:
            live.start()
        except OSError as exc:
            self.live_error = (f"Presenters can't go live: port {st.live_port} or {st.live_port + 1} "
                               f"is in use by another program ({exc.strerror or exc})")
            logger.warning("%s: %s", st.name, self.live_error)
            return
        self.live_input = live

    def update_live_input(self) -> None:
        """Presenters and passwords changed while on air: they apply to the
        next presenter to connect (a new port waits for the next time on air)."""
        st, live = self.station, self.live_input
        if live is None or not st.live or st.live_port != live.port:
            return
        live.password = st.live_password
        live.presenters = {p["password"]: p["name"] for p in st.presenters}
        live.level = st.live_level
        live.record_dir = self.recordings_folder() if st.record_live else None

    def recordings_folder(self) -> Path:
        """Where this station's live shows are recorded: a folder named after it."""
        name = "".join(c for c in self.station.name if c.isalnum() or c in " -_'&.").strip() or self.station.id
        return self.recordings_root / name

    def _go_live(self, source: LiveSource) -> bool:
        """A presenter has connected: on air, the music fading out under them."""
        ch = self.channel
        if ch is None or self.state != "on":
            return False
        name = source.presenter or "Live"
        self._live_presenter = source.presenter
        title = f"{self.station.name}: {name}" if source.presenter else f"{self.station.name}: Live"

        def hand_over() -> None:
            # The music carries on until their audio is actually coming
            # through, so the hand-over has no gap.
            if not source.has_audio.wait(LIVE_FIRST_AUDIO_SECONDS) or source.ended.is_set():
                logger.warning("%s: %s connected but sent no audio", self.station.name, name)
                source.close()
                return
            if self.channel is not ch or self.state != "on":
                source.close()
                return
            interrupted = self._interrupted if ch.in_show else (ch.now.index if ch.now else 0)
            self.show_on = None
            logger.info("%s: %s is live", self.station.name, name)
            ch.go_live(source, after=self._after_show(interrupted), on_title=self._live_played, title=title)
        threading.Thread(target=hand_over, name="live-hand-over", daemon=True).start()
        return True

    def end_live(self) -> None:
        """Take the presenter off air. Their encoder will try to reconnect,
        so they're kept off for a couple of minutes."""
        if self.live_input:
            self.live_input.end(block_seconds=END_LIVE_BLOCK_SECONDS)

    def _live_played(self, title: str | None, started: float, seconds: float) -> None:
        """A song a presenter played (by the title their encoder sent), or
        their whole show if it sent none, for the play log."""
        if self.rehearsal:
            return
        if title is None:
            artist, name = self._live_presenter, "Live show"
        else:
            artist, sep, name = title.partition(" - ")
            if not sep:
                artist, name = "", title
        self.playlog.add(_local(started), seconds, {
            "title": name.strip(), "artist": artist.strip(), "album": "Live", "duration_ms": None, "path": None,
        })

    def _count(self, done: threading.Event, sender, first: float = 5.0) -> None:
        """Ask the server how many are listening, now and then."""
        wait = first
        while not done.wait(wait):
            wait = COUNT_SECONDS
            try:
                counts = sender.count_listeners()
            except Exception as exc:  # an older server, a relay, a firewall: no count
                logger.debug("%s: no listener count: %s", self.station.name, exc)
                counts = None
            if not done.is_set():
                self.audience = {**counts, "at": _local(time.time()).isoformat(timespec="seconds")} if counts else None

    def _jingle(self) -> Track | None:
        """The next jingle, but none while the fallback plays instead of the
        playlist (the fallback may well be jingles itself)."""
        if self.jingles is None or self.playing_fallback():
            return None
        return self.jingles()

    def playing_fallback(self) -> bool:
        ch = self.channel
        return bool(ch and self.state == "on" and (
            ch.on_fallback or (self.fallback_queue is not None and ch.queue is self.fallback_queue)))

    def _fallback(self):
        """The station's fallback, to play once instead of silence, and then
        the playlist again, where the clock says by then."""
        st = self.station
        if not st.fallback:
            return None
        try:
            queue = source_queue("Fallback", st.fallback, st, "fallback")
        except (PlaylistError, OSError) as exc:
            logger.warning("%s: couldn't play the fallback: %s", st.name, exc)
            return None

        def after() -> tuple[Queue, int, float]:
            return (self.queue, *self._resume(self._heard_now(), -1))
        return queue, after

    def on_air_to(self, addr: str, also: bool = False) -> bool:
        """On air now to `addr`: where it went on air, which a server saved
        since (and not yet switched over to) isn't. With `also`, to the
        second server it went on air with, and connected there."""
        if not (self.state == "on" and self.sent_as):
            return False
        if also:
            sent = self.sent_as[-1]
            return bool(sent and self.also and self.also.connected and same_server(sent[0], addr))
        return same_server(self.sent_as[0], addr)

    def logo(self) -> tuple[bytes, str] | None:
        """The station's logo as it is now: (picture, type), or None."""
        name = self.station.logo
        return self.logos.get(name) if name and self.logos else None

    @property
    def target(self) -> str:
        """Where it goes on air: the live server, or the test stream."""
        return self.station.test_server if self.rehearsal else self.station.server

    def _stream_settings(self) -> tuple:
        """What the stream was started with: a change to any of these
        applies only when it next goes on air."""
        st = self.station
        password = (st.test_password or st.password) if self.rehearsal else st.password
        also = "" if self.rehearsal else (st.also_server, st.also_password)
        return (self.target, st.name, st.genre, st.url, st.public, st.bitrate, password, also)

    def _played(self, now: NowPlaying, seconds: float) -> None:
        if self.rehearsal:  # not on air for real: not for the play log
            return
        t = now.track
        self.playlog.add(_local(now.started + now.offset), seconds, {
            "title": t.name, "artist": t.artist, "album": t.album,
            "duration_ms": t.duration_ms, "path": str(t.path) if t.path else None,
        })

    def _watch(self, done: threading.Event) -> None:
        """Switch to the next week's playlist when its week begins, or to the
        week on air when it's edited."""
        while not done.wait(WATCH_SECONDS):
            try:
                xml, self.upcoming = playlist_file(self.station, self.weeks)
                if xml == self.xml and xml.stat().st_mtime == self._xml_mtime:
                    continue
                queue = self._load()
            except (PlaylistError, OSError) as exc:
                logger.warning("%s: couldn't read the new playlist: %s", self.station.name, exc)
                continue
            logger.info("%s: switching to %s after this track", self.station.name, queue.name)
            if self.analyser:
                self.analyser.want(queue.tracks)
            self.queue, self.fallback_queue = queue, None
            # During a show the new week simply comes in after it.
            if self.channel and self.show_on is None:
                self.channel.load(queue, where=self._where)

    # ---- for the page ---------------------------------------------------

    def coming(self, count: int) -> list[dict]:
        """The running order from what's on air now (schedule.plan): the
        song or show playing, then the next `count` - 1, each with its time."""
        ch = self.channel
        now = ch.now if ch and self.state == "on" else None
        if not (now and self.queue and self.queue.tracks):
            return []
        show_on = self.show_on if ch.in_show else None
        if show_on:
            # When it really started (a show after the song starts late).
            began = _local(now.started) - timedelta(seconds=sum(step_seconds(t) for t in ch.queue.tracks[:now.index]))
            show_on = (show_on[0], began, show_on[2])
        shows = [(show, self.show_length(show)) for show in self.shows()]
        return plan(self.queue.tracks, now.index if not show_on else self._interrupted, _local(now.started),
                    datetime.now().astimezone(), shows, self._resume, count=count, show_playing=show_on)

    SOURCE_FRESH = 5.0  # seconds a look at the playlist's folder is good for

    def source(self) -> dict | None:
        """Where the station's weeks come from, the weeks it has and, once
        its playlist is loaded, where the songs are found (sources.py).

        The page asks every two seconds, and the folder can be on a network
        drive that's slow to answer (or gone): it's looked at again after a
        few seconds, or at once when what it depends on changes."""
        st = self.station
        on = self.state != "off"
        key = (st.playlist, json.dumps(st.week_start, sort_keys=True), on, self.xml if on else None,
               self.upcoming if on else None)
        cached = self._source
        if cached and cached[0] == key and time.monotonic() - cached[1] < self.SOURCE_FRESH:
            src = dict(cached[2]) if cached[2] is not None else None
        else:
            src = self._look_at_source(on)
            self._source = (key, time.monotonic(), dict(src) if src is not None else None)
        queue = self.queue if self.queue is not None and self.queue is not self.fallback_queue else None
        if src is not None and queue is not None:
            if self._places[0] is not queue:
                self._places = (queue, music_places([t.path for t in queue.tracks]))
            src["music"] = self._places[1]
        return src

    def _look_at_source(self, on: bool) -> dict | None:
        st = self.station
        now_file, upcoming = (self.xml, self.upcoming) if on else (None, None)
        folder = Path(st.playlist).expanduser() if st.playlist.strip() else None
        if now_file is None and self.weeks is not None and folder is not None and folder.is_dir():
            # Off air: the week that would play, without remembering it.
            now_file, upcoming = self.weeks.pick(st.id, folder, WeekStart.parse(st.week_start), remember=False)
        return weeks_source(st.playlist, self.studio_weeks, now_file, upcoming)

    def status(self) -> dict:
        st = self.station
        inner = getattr(self.sender, "_sender", self.sender)
        also = self.also if self.state == "on" else None
        out = {
            "station": st.to_json(secrets=False),
            "state": self.state,
            "rehearsal": self.rehearsal,
            "error": self.error,
            "retry_in": round(max(0.0, self.retry_at - time.time())) if self.retry_at else None,
            "next_week": {"name": self.upcoming[0].stem, "at": self.upcoming[1].isoformat(timespec="minutes")}
            if self.upcoming else None,
            "server": getattr(self.sender, "describe", None),
            "serving": isinstance(getattr(inner, "main", inner), ServeSender),
            "changed": self.state == "on" and self.sent_as is not None and self.sent_as != self._stream_settings(),
            "connected": bool(self.sender and self.sender.connected),
            "also": {"server": also.describe, "connected": also.connected, "problem": also.problem} if also else None,
            "playlist": None,
            "source": self.source(),
            "file": str(self.xml) if self.xml else None,
            "now": None,
            "order": [],
            "stuck": bool(self.channel and self.channel.stuck),
            "on_fallback": self.playing_fallback(),
            "listening": self.listeners.count,
            "audience": self.audience if self.state == "on" else None,
            "measuring": self.analyser.pending() if self.analyser and self.state == "on" else 0,
        }
        ch = self.channel
        # On air, the playlist is the one playing; a new week waiting for the
        # end of the track is shown as next.
        playing = ch.queue if ch and self.state == "on" and not ch.in_show else self.queue
        if playing:
            out["playlist"] = _playlist_info(playing)
            if self.queue is not None and self.queue is not playing:
                out["playlist"]["next"] = _playlist_info(self.queue)
        if st.live:
            out["live_input"] = {"port": st.live_port, "listening": self.live_input is not None,
                                 "error": self.live_error if self.state == "on" else None}
        live = ch.live if ch and self.state == "on" else None
        if live is not None:
            out["live"] = {"presenter": live.presenter, "title": live.title, "address": live.address,
                           "recording": str(live.recording) if live.recording else None,
                           "since": _local(live.since).isoformat(timespec="seconds"),
                           "elapsed": round(time.time() - live.since)}
        now = ch.now if ch and self.state == "on" else None
        if now and ch:
            t = now.track
            out["now"] = {
                "index": now.index, "title": t.name, "artist": t.artist, "album": t.album,
                "started": _local(now.started).isoformat(timespec="seconds"),
                "elapsed": round(max(0.0, time.time() - now.started), 1),
                "seconds": round(track_seconds(t), 1),
                "gain_db": round(now.gain_db, 1),
                "levelled_by": now.levelled_by,
            }
            if ch.jingle is not None:
                out["now"]["jingle"] = ch.jingle.name
            if ch.in_show and self.show_on:
                out["now"]["show"] = self.show_on[0].name
            out["order"] = self.coming(30)
        out["shows"] = [{**show.to_json(), "label": show.label(), "seconds": round(self.show_length(show), 1)}
                        for show in self.shows()]
        return out


class ServerApp:
    def __init__(self, store: ConfigStore, ffmpeg: str | None = None, login: Login | None = None) -> None:
        self.store = store
        self.login = login or Login()
        bundle = mac_app_bundle()
        self.move_first = bundle is not None and macmove.cannot_update_here(bundle)
        self.ffmpeg_error: str | None = None
        if ffmpeg is None:
            try:
                ffmpeg = find_ffmpeg()
                if not has_mp3_encoder(ffmpeg):
                    self.ffmpeg_error = f"{ffmpeg} has no MP3 encoder (libmp3lame)"
                    ffmpeg = None
            except FfmpegMissing as exc:
                self.ffmpeg_error = str(exc)
        self.ffmpeg = ffmpeg
        self.weeks = WeekPicker(self.store.home / "weeks.json")
        self.awake = KeepAwake()
        self.analyser = Analyser(self.ffmpeg, self.store.home / "analysis.json")
        self.logos = LogoStore(self.store.home / "logos")
        self.runners: dict[str, StationRunner] = {}
        for st in self.config.stations:
            self.runners[st.id] = self._new_runner(st)
        self.started = time.time()
        self.updater: selfupdate.Updater | None = None  # set by web.make_server
        self.remote = None  # web.RemoteAccess, set by web.make_server
        self.studio = None  # studiolink.StudioLink, set by web.make_server
        self.feed = None  # feed.FeedPublisher, set by web.make_server
        self.duckdns = netcheck.DuckDns(self)
        self._net_lock = threading.Lock()
        self._net_checking = False
        self.router_state: dict | None = None  # the router's port forwarding, when last looked at
        self._lan: tuple[float, str | None] = (0.0, None)  # (when, this computer's home-network address)
        self._lan_looking = False
        self.alerts = alerts.Watcher(self)
        self._stopped = threading.Event()
        self._watching = False
        # Settings › Backup: the backup chosen to restore; while one's restored, nothing else changes.
        self.backup_waiting = kit.Waiting()
        self._restoring = threading.Lock()
        self.latest: str | None = None  # the newest release, once looked up

    def _new_runner(self, st: Station) -> StationRunner:
        runner = StationRunner(st, self.ffmpeg, self.store.home / "logs", weeks=self.weeks, awake=self.awake,
                               analyser=self.analyser)
        runner.logos = self.logos
        runner.studio_weeks = self.store.home / "weeks"
        return runner

    @property
    def config(self) -> Config:
        return self.store.config

    def resume(self) -> None:
        """Put back on air the stations that were on air when the app closed,
        and start watching them for alerts."""
        for st in self.config.stations:
            if st.on_air:
                self.runners[st.id].start()
        if not self._watching:
            self._watching = True
            threading.Thread(target=self.alerts.run, args=(self._stopped,), name="alerts", daemon=True).start()

    # ---- Settings › Backup (backup.py) ------------------------------------

    def _not_restoring(self) -> None:
        if self._restoring.locked():
            raise ValueError("Station Server is being restored from a backup: try again in a moment")

    def check_restorable(self) -> None:
        """A restore needs every station off air (and leaves them off)."""
        on = [r.station.name for r in self.runners.values() if r.state in ("starting", "on", "waiting")]
        if on:
            raise kit.BackupError(f"Take every station off air first: {', '.join(on)} "
                                  f"{'is' if len(on) == 1 else 'are'} on air.")

    def restore_settings(self, data: dict, weeks_state: bytes | None, weeks: dict[str, bytes],
                         logos: dict[str, bytes], before=None) -> list[str]:
        """The backup's settings, logos and Station Studio's weeks in place
        of these (backup.py), every station off air, without a restart:
        the stations made anew, phone access, Station Studio's link, the
        website feed and DuckDNS started or stopped to match. `before`,
        called once nothing else can change and before anything does,
        saves what's here. Anything to tell the person, in words."""
        from station_server import backup
        from station_server.config import needs_passwords

        if not self._restoring.acquire(blocking=False):
            raise kit.BackupError("A backup is being restored already.")
        try:
            self.check_restorable()
            if before is not None:
                before()
            notes: list[str] = []
            data = backup.keep_ours(data, self.config)
            for st in data.get("stations") or []:
                if isinstance(st, dict):
                    st["on_air"] = False  # put back on air by hand, when ready
            if data.get("remote") and not data.get("remote_password"):
                data["remote"] = False
                notes.append("Phone access is off: set its password in Settings › Phone access to turn it on again.")
            if data.get("feed") and not data.get("feed_token"):
                data["feed"] = False
                notes.append("The website feed is off: give the GitHub token again in Settings › Website.")
            if data.get("duckdns_name") and not data.get("duckdns_token"):
                notes.append("DuckDNS is off: give its token again in Settings › Internet (this backup left it out).")
            if data.get("studio_link") and not data.get("studio_code"):
                from station_server.studiolink import new_code
                data["studio_code"] = new_code()
                notes.append("Station Studio's link has a new code: link Station Studio again with it "
                             "(Settings › Station Studio).")
            alerts = data.get("alerts") if isinstance(data.get("alerts"), dict) else {}
            if alerts.get("smtp_user") and not alerts.get("smtp_password"):
                notes.append("Enter the alert email's password again in Settings › Alerts: this backup left it out.")
            for name, image in logos.items():
                try:
                    self.logos.save(image)  # named by what's in it: the name it had
                except ValueError:
                    logger.warning("A logo in the backup isn't a picture, so it was left out: %s", name)
            self._put_weeks(weeks, weeks_state)
            old = self.runners
            cfg = self.store.replace(data)
            for runner in old.values():
                runner.stop()
            self.runners = {st.id: self._new_runner(st) for st in cfg.stations}
            self.logos.prune({st.logo for st in cfg.stations if st.logo})  # (in the before-restore backup)
            missing = [st.name for st in cfg.stations if needs_passwords(st)]
            if missing:
                notes.append(f"Enter the passwords again for {', '.join(missing)} (Edit › Server and "
                             "Edit › Live shows): this backup left them out.")
            gone = [st.name for st in cfg.stations if st.playlist and not Path(st.playlist).expanduser().exists()]
            if gone:
                notes.append(f"The playlist for {', '.join(gone)} isn't on this computer: choose it in "
                             "Edit › Station.")
            notes.extend(self.store.warnings)
        finally:
            self._restoring.release()
        for part in (self.remote, self.studio, self.feed):
            if part is not None:
                part.apply()
        self.duckdns.apply()
        return notes

    def _put_weeks(self, weeks: dict[str, bytes], state: bytes | None) -> None:
        """Station Studio's weeks from a backup in place of these: written
        beside, then swapped in, so a failure part way leaves these."""
        home = self.store.home
        folder, fresh, old = home / "weeks", home / ".weeks-restoring", home / ".weeks-before"
        for leftover in (fresh, old):
            shutil.rmtree(leftover, ignore_errors=True)
        for name, blob in weeks.items():
            kit.write_file(fresh / name, blob)
        if folder.exists():
            folder.replace(old)
        try:
            if fresh.exists():
                fresh.replace(folder)
        except OSError:
            if old.exists() and not folder.exists():
                old.replace(folder)  # these weeks back, as they were
            raise
        shutil.rmtree(old, ignore_errors=True)
        path = home / "weeks.json"
        if state is None:
            path.unlink(missing_ok=True)
        else:
            kit.write_file(path, state)
        self.weeks = WeekPicker(path)

    def save_settings(self, data: dict) -> None:
        """Settings › the app's own settings (not a station's)."""
        self._not_restoring()
        cfg = self.config
        # Checked before anything changes, so a bad one changes nothing.
        appearance = clean_appearance(data["appearance"]) if "appearance" in data else cfg.appearance
        cfg.appearance = appearance
        if "alerts" in data:
            cfg.alerts = clean_alerts(data["alerts"] if isinstance(data["alerts"], dict) else {}, cfg.alerts)
        if "remote_password" in data and str(data["remote_password"] or ""):
            password = str(data["remote_password"])
            if len(password) < 8:
                raise ValueError("Use a password of at least 8 characters")
            cfg.remote_password = password
        if "remote_port" in data:
            cfg.remote_port = clean_port(data["remote_port"])
        if "studio_port" in data:
            cfg.studio_port = clean_port(data["studio_port"])
        if data.get("studio_new_code") or (data.get("studio_link") and not cfg.studio_code):
            from station_server.studiolink import new_code
            cfg.studio_code = new_code()
        if "studio_link" in data:
            cfg.studio_link = bool(data["studio_link"])
        if "feed_repo" in data:
            from station_server.feed import clean_repo
            cfg.feed_repo = clean_repo(str(data["feed_repo"] or ""))
        if str(data.get("feed_token") or "").strip():  # blank keeps the token
            cfg.feed_token = str(data["feed_token"]).strip()
        if "feed" in data:
            if data["feed"] and not (cfg.feed_repo and cfg.feed_token):
                raise ValueError("Give the GitHub repository and its token first")
            cfg.feed = bool(data["feed"])
        # Checked before anything changes, so a name without its token isn't
        # left half-saved (and blocking every later save).
        dd_name = netcheck.clean_duckdns(data["duckdns_name"]) if "duckdns_name" in data else cfg.duckdns_name
        dd_token = "" if not dd_name else (str(data.get("duckdns_token") or "").strip() or cfg.duckdns_token)
        if dd_name and not dd_token and "duckdns_name" in data:
            # (asked of a save that sets the name: one restored from a backup
            # without its token is kept, off, and blocks no other save)
            raise ValueError("Give the DuckDNS token too (it's on duckdns.org once signed in)")
        cfg.duckdns_name, cfg.duckdns_token = dd_name, dd_token
        if "remote" in data:
            if data["remote"] and not cfg.remote_password:
                raise ValueError("Set a password first")
            cfg.remote = bool(data["remote"])
        cfg.open_window = bool(data.get("open_window", cfg.open_window))
        cfg.check_updates = bool(data.get("check_updates", cfg.check_updates))
        if not cfg.check_updates:
            self.latest = None  # no more notices until checked by hand
        self.store.save()
        if "login" in data:
            self.login.set(bool(data["login"]))
        if self.remote is not None and any(k in data for k in ("remote", "remote_password", "remote_port")):
            self.remote.apply()
        if self.studio is not None and any(k in data for k in ("studio_link", "studio_port", "studio_new_code")):
            self.studio.apply()
        if self.feed is not None and any(k in data for k in ("feed", "feed_repo", "feed_token")):
            self.feed.apply()
        if any(k in data for k in ("duckdns_name", "duckdns_token")):
            self.duckdns.apply()

    # ---- streaming from this computer: Settings › Internet -----------------

    def streaming_here(self) -> list[dict]:
        """The stations streaming from this computer (live server, not test)."""
        out = []
        for st in self.config.stations:
            port = serve_port(st.server)
            if port is not None:
                out.append({"id": st.id, "name": st.name, "port": port, "bitrate": st.bitrate,
                            "max": serve_max(st.server)})
        return out

    def internet(self) -> dict:
        """What Settings › Internet shows: the last check, the stations
        streaming from here with a suggested cap, the router and DuckDNS."""
        check = self.config.net_check or {}
        here = self.streaming_here()
        if check.get("upload_mbps"):
            here = netcheck.suggest(float(check["upload_mbps"]), here)
        name = self.config.duckdns_name
        return {
            "check": check or None, "checking": self._net_checking, "stations": here,
            "router": self.router_state, "lan": self.lan_address() if here else None,
            "duckdns": {"name": name, "has_token": bool(self.config.duckdns_token),
                        "host": f"{name}.duckdns.org" if name else None, "last": self.duckdns.last},
        }

    def lan_address(self, find=upnp.lan_addresses, wait: bool = False) -> str | None:
        """This computer's address on the home network, for phones on the
        same Wi-Fi (the outside address often doesn't work from inside the
        house). Looked up at most once a minute, in the background, since
        asking for the computer's own name can be slow."""
        known = (self.router_state or {}).get("here")
        if known:
            return known
        when, addr = self._lan
        if (not when or time.monotonic() - when > 60) and not self._lan_looking:
            self._lan_looking = True

            def look():
                try:
                    found = find()
                except OSError:
                    found = []
                self._lan = (time.monotonic(), found[0] if found else None)
                self._lan_looking = False
            t = threading.Thread(target=look, daemon=True)
            t.start()
            if wait:
                t.join()
                return self._lan[1]
        return addr

    def check_internet(self, upload=netcheck.upload_mbps, address=netcheck.public_address) -> dict:
        """Measure the upload and find the public address (about 10 s)."""
        with self._net_lock:
            if self._net_checking:
                raise ValueError("A check is already running")
            self._net_checking = True
        try:
            mbps = upload()
            self.config.net_check = {"upload_mbps": mbps, "address": address(),
                                     "at": _local(time.time()).isoformat(timespec="seconds")}
            self.store.save()
        finally:
            self._net_checking = False
        return self.internet()

    def router(self, action: str, port: int | None = None, find=upnp.find_gateway) -> dict:
        """The router's port forwarding (UPnP): look, open or close a port."""
        ports = [s["port"] for s in self.streaming_here()]
        if action in ("open", "close") and port not in ports:
            raise ValueError("That port isn't a station streaming from this computer")
        try:
            gw = find()
            if action == "open":
                gw.forward(port)
            elif action == "close":
                gw.unforward(port)
            self.router_state = {"found": True, "error": None, "address": gw.external_address(),
                                 "here": gw.local_address(), "ports": {str(p): gw.mapping(p) for p in ports}}
        except (upnp.UpnpError, OSError) as exc:
            self.router_state = {"found": False, "error": str(exc), "address": None, "here": None, "ports": {}}
        return self.internet()

    def set_listener_cap(self, sid: str, most: int) -> None:
        """Most listeners for a station streaming from here (Use N)."""
        self._not_restoring()
        st = self._runner(sid).station
        if serve_port(st.server) is None:
            raise ValueError("That station isn't streaming from this computer")
        if not 1 <= int(most) <= 500:
            raise ValueError("Allow between 1 and 500 listeners")
        st.server = with_serve_max(st.server, int(most))
        self.store.save()

    def test_alert(self) -> list[str]:
        """Settings › Alerts › Send a test: returns where it went."""
        cfg = self.config.alerts
        if not (cfg.ntfy or cfg.email_to):
            raise ValueError("Set up a phone notification or an email first, and save")
        errors = alerts.send(cfg, "Station Server test alert",
                             "This is how Station Server tells you a station is off air.")
        if errors:
            raise OSError("; ".join(errors))
        return [w for w, on in (("your phone", cfg.ntfy), (cfg.email_to, cfg.email_to)) if on]

    def check_for_updates(self, force: bool = False, fetch=None) -> str | None:
        """Look for a new version: at most once a day unless `force`, and
        not at all with Settings › Tell me when a new version is out off.
        A forced check (Check for updates) raises if GitHub can't be asked."""
        if force or self.config.check_updates:
            self.latest = updates.latest_version(self.store.home / "update-check.json", fetch=fetch,
                                                 force=force, quiet=not force)
        return self.latest

    def state(self) -> dict:
        latest = self.latest if updates.is_newer(self.latest, __version__) else None
        kind = self.updater.kind if self.updater else selfupdate.install_kind()
        return {
            "version": __version__,
            # Help › Report a problem: the issue link and the log file.
            "report": problem_report.details("Station Server", __version__, kind),
            "update": latest,
            # What the releases since this one change (Update now's What's new).
            "update_notes": updates.notes_since(self.store.home / "update-check.json", latest),
            "updating": self.updater.status() if self.updater else None,
            "can_update": kind in ("mac", "windows"),
            "release_page": selfupdate.release_page(latest) if latest else None,
            "check_updates": self.config.check_updates,
            "appearance": self.config.appearance,
            "alerts": {**self.config.alerts.to_json(secrets=False), "last": self.alerts.last},
            "remote": self.remote.status() if self.remote else None,
            "studio": self.studio.status() if self.studio else None,
            "feed": self.feed.status() if self.feed else None,
            "internet": self.internet(),
            "ffmpeg": self.ffmpeg,
            "ffmpeg_error": self.ffmpeg_error,
            "warnings": self.store.warnings,
            "open_window": self.config.open_window,
            "login": self.login.enabled(),
            "bundled": bundled(),
            # The downloaded Mac app, which has a window of its own (macwindow.py).
            "mac_app": mac_app_bundle() is not None,
            # Run from its disk image: Move to Applications in place of Update now.
            "move_first": self.move_first,
            "stations": [self.runners[s.id].status() for s in self.config.stations],
            # Where the weeks Station Studio sends are kept, a folder per station (Edit › Station says).
            "weeks_folder": shown(self.store.home / "weeks"),
        }

    def _runner(self, sid: str) -> StationRunner:
        if sid not in self.runners:
            raise KeyError(sid)
        return self.runners[sid]

    def save_station(self, data: dict, sid: str | None = None) -> Station:
        """Add a station, or change one (taking effect the next time it goes
        on air; the page offers to restart it)."""
        self._not_restoring()
        existing = self.config.station(sid) if sid else None
        if sid and existing is None:
            raise KeyError(sid)
        st = clean_station(data, existing)
        if st.live:
            taken = {8770} | ({self.config.remote_port} if self.config.remote else set())
            for other in self.config.stations:
                if other.id != st.id and other.live:
                    taken |= {other.live_port, other.live_port + 1}
            if {st.live_port, st.live_port + 1} & taken:
                raise ValueError(f"Live shows port {st.live_port} (or the one above) is used by another station "
                                 "or by Station Server: choose another")
        if existing:
            i = self.config.stations.index(existing)
            self.config.stations[i] = st
            runner = self.runners[sid]
            runner.station = st
            runner.update_live_input()
            if runner.state == "error":  # the old problem may be what was just fixed
                runner.state, runner.error = "off", None
        else:
            self.config.stations.append(st)
            self.runners[st.id] = self._new_runner(st)
        self.store.save()
        return st

    def set_logo(self, sid: str, image: bytes | None) -> None:
        """Edit › Station › Logo: a picture (PNG, JPEG, GIF or WebP, up to
        256 KB), or None for no logo. It shows at once on the station's
        stream page, and in the feed when it's next published."""
        self._not_restoring()
        st = self._runner(sid).station
        st.logo = self.logos.save(image) if image else ""
        self.store.save()
        self.logos.prune({s.logo for s in self.config.stations if s.logo})
        if self.feed is not None:  # the website and Station Player see it soon
            self.feed.publish_station(st.name)

    def delete_station(self, sid: str) -> None:
        self._not_restoring()
        runner = self._runner(sid)
        runner.stop()
        self.config.stations = [s for s in self.config.stations if s.id != sid]
        del self.runners[sid]
        self.weeks.forget(sid)
        self.store.save()
        self.logos.prune({s.logo for s in self.config.stations if s.logo})

    def set_on_air(self, sid: str, on: bool, rehearse: bool = False) -> None:
        """On or off air; `rehearse` goes on air to the test stream instead
        (not remembered at restart, not in the play log, no alerts). Going
        live from a rehearsal switches over."""
        self._not_restoring()
        runner = self._runner(sid)
        if on:
            if rehearse and not runner.station.test_server:
                raise ValueError("Set a test stream in Edit › Server first")
            st = runner.station
            addr, password = (st.test_server, st.test_password or st.password) if rehearse else (st.server, st.password)
            if addr and not addr.lower().startswith("serve://") and not password:
                # restored from a backup that left it out: it would only be refused
                raise ValueError("Enter the source password first (Edit › Server)")
            if runner.rehearsal != rehearse and runner.state in ("starting", "on", "waiting"):
                runner.stop()
            runner.rehearsal = rehearse
            runner.start()
        else:
            runner.stop()
            runner.rehearsal = False
        runner.station.on_air = on and not rehearse
        self.store.save()

    def restart(self, sid: str) -> None:
        runner = self._runner(sid)
        runner.stop()
        runner.start()

    def skip(self, sid: str) -> None:
        self._runner(sid).skip()

    def end_live(self, sid: str) -> None:
        self._runner(sid).end_live()

    def check_playlist(self, data: dict) -> dict:
        """What the playlist settings in `data` would play (before saving)."""
        st = clean_station(data, self.config.station(data.get("id") or ""))
        xml, _ = playlist_file(st, self.weeks, remember=False)
        queue = load_queue(xml, st.music_folders, st.remaps)
        return {
            "file": str(xml), "name": queue.name, "tracks": len(queue.tracks),
            "missing_count": len(queue.missing),
            "hours": round(sum(track_seconds(t) for t in queue.tracks) / 3600, 1),
        }

    def check_server(self, data: dict, sid: str | None = None) -> dict:
        """Connect to the server in `data` (its test stream, with `test`)
        and leave again. Uses the saved password when none is typed."""
        existing = self.config.station(sid) if sid else None
        st = clean_station(data, existing)
        test = bool(data.get("test"))
        if not (st.test_server if test else st.server):
            raise ValueError("Enter the test stream's address" if test else "Enter the server address")
        return self._try_server(st, test)

    def diagnose_server(self, data: dict) -> dict:
        """Help › Icecast and SHOUTcast, and Edit › Server's Test connection:
        the server at data["server"], step by step (servercheck.py). With a
        station's `id`, its saved password is used when none is typed."""
        from station_server import servercheck
        addr = str(data.get("server") or "").strip()
        password = str(data.get("password") or "")
        sid = data.get("id") or None
        existing = self.config.station(sid) if sid else None
        test = bool(data.get("test"))
        also = bool(data.get("also"))
        saved = None
        # The saved password goes only to the server it was saved for, not
        # to whatever address is typed in its place.
        if existing and also:
            if same_server(addr, existing.also_server):
                saved = existing.also_password or address_password(existing.also_server)
        elif existing and same_server(addr, existing.test_server if test else existing.server):
            saved = (existing.test_password or existing.password or address_password(existing.test_server)) if test \
                else (existing.password or address_password(existing.server))
        typed = bool(password)
        password = password or saved or ""
        runner = self.runners.get(sid) if sid else None
        on_air = bool(runner and runner.on_air_to(addr, also) and (not typed or password == saved))
        return servercheck.diagnose(addr, password, on_air=on_air)

    def _try_server(self, st: Station, test: bool = False) -> dict:
        """Can this station go on air there? A station already on air there
        isn't disturbed, and nor is another source (Winamp, say): a server
        takes one source at a time, so that's reported instead."""
        addr = st.test_server if test else st.server
        password = (st.test_password or st.password) if test else st.password
        runner = self.runners.get(st.id)
        if runner and runner.on_air_to(addr):
            counts = runner.audience
            if counts is None:
                try:
                    counts = runner.sender.count_listeners()
                except Exception:  # an older server or a firewall: no counts
                    counts = None
            return {"server": runner.sender.describe, "on_air": True, "counts": counts}
        sender = sender_from_url(addr, StreamInfo(name=st.name), password or None)
        if someone_sending(sender):
            raise InUse(IN_USE.format(server=sender.describe))
        sender.connect()
        sender.close()
        try:
            counts = sender.count_listeners()
        except Exception:  # an older server or a firewall: no counts
            counts = None
        return {"server": sender.describe, "on_air": False, "counts": counts}

    def _try_also(self, runner: StationRunner) -> tuple[str, str]:
        """The Ready check's line for the second server: (status, detail)."""
        st = runner.station
        # On air to it now: how that's going (not a server saved since).
        sent = runner.sent_as[-1] if runner.state == "on" and runner.sent_as else None
        also = runner.also if sent and same_server(sent[0], st.also_server) else None
        if also is not None:
            if also.connected:
                return "ok", f"Sending to {also.describe} too"
            why = f": {also.problem}" if also.problem else ""
            return "fail", f"Can't reach {also.describe}{why}. The station stays on air and keeps trying."
        try:
            sender = sender_from_url(st.also_server, StreamInfo(name=st.name), st.also_password or None)
            if someone_sending(sender):
                return "warn", f"{IN_USE.format(server=sender.describe)} Do that just before Go live."
            sender.connect()
            sender.close()
            return "ok", f"{sender.describe} accepted the password; the live stream goes there too"
        except (SenderError, OSError, ValueError) as exc:
            return "fail", str(exc)

    def ready_check(self, sid: str) -> list[dict]:
        """Everything a station needs to run by itself, checked in one go
        (the station page's Ready check): each is ok, warn or fail."""
        runner = self._runner(sid)
        st = runner.station
        out: list[dict] = []

        def add(name: str, status: str, detail: str) -> None:
            out.append({"name": name, "status": status, "detail": detail})

        add("ffmpeg", "ok" if self.ffmpeg else "fail", self.ffmpeg or self.ffmpeg_error or "not found")
        try:
            xml, upcoming = playlist_file(st, self.weeks, remember=False)
            queue = load_queue(xml, st.music_folders, st.remaps)
            hours = sum(track_seconds(t) for t in queue.tracks) / 3600
            found = len(queue.tracks)
            if not found:
                add("Playlist", "fail", f"{xml.name}: none of its {len(queue.missing)} tracks can be found. "
                    "Add the folder the music is in under Music folders.")
            elif queue.missing:
                add("Playlist", "warn", f"{queue.name}: {found} tracks, {hours:.1f} hours; {len(queue.missing)} can't "
                    "be found and will be left out (listed on the station page).")
            else:
                add("Playlist", "ok", f"{queue.name}: all {found} tracks found, {hours:.1f} hours")
            if upcoming:
                add("Next week", "ok", f"{upcoming[0].stem} goes on {upcoming[1]:%A %d %B %H:%M}")
        except (PlaylistError, OSError) as exc:
            add("Playlist", "fail", str(exc))
        for label, test in (("Live server", False), ("Test stream", True)):
            if not (st.test_server if test else st.server):
                if not test:
                    add(label, "fail", "Not set: enter it in Edit › Server")
                continue
            try:
                r = self._try_server(st, test)
                counts = r.get("counts")
                port = serve_port(st.test_server if test else st.server)
                if port is not None:  # streaming from this computer
                    here = next(iter(lan_addresses()), "this computer's address")
                    detail = (f"Streaming from this computer, {counts['listeners']} listening" if r["on_air"]
                              else f"Port {port} is free on this computer")
                    detail += (f". Listeners on this network: http://{here}:{port}/ . From outside it, forward "
                               f"port {port} on the router to this computer.")
                    add(label, "ok", detail)
                    continue
                if r["on_air"]:
                    detail = f"On air to {r['server']} now" + (f", {counts['listeners']} listening" if counts else "")
                else:
                    detail = f"{r['server']} accepted the password"
                if not counts:
                    detail += " (its listener count can't be read, so the page won't show one)"
                add(label, "ok", detail)
            except InUse as exc:  # Winamp still live there: expected until the switch-over
                add(label, "warn", f"{exc} Do that just before Go live; the rest can be checked then.")
            except (SenderError, OSError, ValueError) as exc:
                add(label, "fail", str(exc))
        if st.also_server:
            add("Second server", *self._try_also(runner))
        if serve_port(st.server) is not None:
            mine = next((x for x in self.internet()["stations"] if x["id"] == st.id), None)
            if mine is None or "suggested" not in mine:
                add("Internet", "warn", "Not checked: Settings › Internet measures the upload and suggests how "
                    "many listeners this computer can take")
            elif mine["max"] > mine["suggested"]:
                add("Internet", "warn", f"Up to {mine['max']} listeners are allowed, but the upload "
                    f"({self.config.net_check['upload_mbps']} Mbps) suits about {mine['suggested']}: lower it in "
                    "Settings › Internet, or they may stutter")
            else:
                add("Internet", "ok", f"Upload {self.config.net_check['upload_mbps']} Mbps suits about "
                    f"{mine['suggested']} listeners; up to {mine['max']} are allowed")
        if st.fallback:
            try:
                fb = source_queue("Fallback", st.fallback, st, "fallback")
                add("Fallback", "ok", f"{len(fb.tracks)} tracks")
            except (PlaylistError, OSError) as exc:
                add("Fallback", "fail", str(exc))
        else:
            add("Fallback", "warn", "None set: if the music can't be read, the station sends silence")
        if st.jingles:
            try:
                bag = JingleBag(st)
                found = bag.load()
                add("Jingles", "ok", f"{len(found)} jingles, about {bag.seconds:.0f} s each, "
                    f"one after every {st.jingle_every} songs")
            except (PlaylistError, OSError) as exc:
                add("Jingles", "fail", str(exc))
        for show in runner.shows():
            if not runner.show_length(show):
                add(f"Show: {show.name}", "fail", f"{show.source} can't be found or played")
        if st.live:
            ports = f"{st.live_port} and {st.live_port + 1}"
            here = next(iter(lan_addresses()), "this computer's address")
            where = (f"Presenters connect to {here} port {st.live_port}. From outside this network, forward "
                     f"ports {ports} on the router to this computer.")
            if st.record_live:
                where += f" Shows are recorded to {runner.recordings_folder()}."
            if runner.live_input is not None:
                add("Live shows", "ok", f"Listening for presenters. {where}")
            elif runner.state == "on" and runner.live_error:
                add("Live shows", "fail", runner.live_error)
            elif all(port_free(p) for p in (st.live_port, st.live_port + 1)):
                add("Live shows", "ok", f"Ports {ports} are free; presenters can connect while it's on air. {where}")
            else:
                add("Live shows", "fail", f"Port {st.live_port} or {st.live_port + 1} is in use by another program: "
                    "choose another port in Edit › Live shows")
        add("Start at login", "ok" if self.login.enabled() else "warn",
            "On" if self.login.enabled() else "Off: after a restart or power cut the station stays off air "
            "until someone opens Station Server (Settings › General)")
        alerts_to = [w for w, on in (("phone", self.config.alerts.ntfy), ("email", self.config.alerts.email_to)) if on]
        add("Alerts", "ok" if alerts_to else "warn",
            f"To your {' and '.join(alerts_to)}" if alerts_to else "Off: nobody is told if it goes off air (Settings › Alerts)")
        return out

    def playlog_csv(self, sid: str, first: date, last: date) -> tuple[str, int, str]:
        runner = self._runner(sid)
        body, count = runner.playlog.csv(first, last)
        return body, count, runner.station.name

    def diagnostics(self, lines: int = 200) -> str:
        """A report to send when asking for help: versions, each station's
        state and the end of the log, with passwords taken out."""
        import platform
        import sys
        out = [
            f"Station Server {__version__}",
            f"{platform.platform()} · Python {platform.python_version()}"
            + (" · downloaded app" if getattr(sys, "frozen", False) else ""),
            f"ffmpeg: {self.ffmpeg or self.ffmpeg_error}",
            f"Start at login: {'on' if self.login.enabled() else 'off'}"
            f" · keeping the computer awake: {'yes' if self.awake.held else 'no'}",
            f"Station Studio link: {'on, port %s' % self.config.studio_port if self.config.studio_link else 'off'}",
            f"Website feed: {'on, ' + self.config.feed_repo if self.config.feed else 'off'}"
            + (f" · {self.feed.error}" if self.feed and self.feed.error else ""),
            "",
        ]
        for st in self.config.stations:
            r = self.runners[st.id]
            out.append(f"{st.name}: {r.state}" + (f" ({r.error})" if r.error else ""))
            out.append(f"  server {st.server or '-'} · playlist {r.xml or st.playlist or '-'}"
                       f" · {st.start_mode} · {len(st.shows)} show(s)")
            if r.channel and r.channel.now and r.state == "on":
                out.append(f"  playing {r.channel.now.track.artist} - {r.channel.now.track.name}"
                           f" · {'connected' if r.sender and r.sender.connected else 'reconnecting'}")
        log = self.store.home / "station-server.log"
        out += ["", f"Last lines of {log}:"]
        try:
            with log.open(encoding="utf-8", errors="replace") as fh:
                out += [line.rstrip("\n") for line in fh.readlines()[-lines:]]
        except OSError:
            out.append("(no log)")
        text = "\n".join(out)
        cfg = self.config
        secrets = {p for s in cfg.stations for p in (s.password, s.test_password, s.also_password) if p}
        secrets |= {x for x in (cfg.alerts.smtp_password, cfg.remote_password, cfg.alerts.ntfy, cfg.studio_code,
                                cfg.feed_token, cfg.duckdns_token) if x}
        secrets |= {p for s in cfg.stations for p in [s.live_password] + [x["password"] for x in s.presenters] if p}
        for secret in secrets:
            text = text.replace(secret, "********")
        return re.sub(r"(://[^/@\s]*?:)[^/@\s]*@", r"\1********@", text)

    def shutdown(self) -> None:
        """Stop every station, remembering which were on air."""
        self._stopped.set()
        if self.remote is not None:
            self.remote.stop()
        if self.studio is not None:
            self.studio.stop()
        if self.feed is not None:
            self.feed.stop()
        self.duckdns.stop()
        for runner in self.runners.values():
            runner.stop()
