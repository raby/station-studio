"""Runs scheduled weeks (engine/schedule.py), inside Studio.

A thread started with the app (api/main.py's lifespan) looks every half
minute for schedules whose time has come, and runs each: it works out
the week, generates it exactly as the Generate button does (the same
background job, api/routers/jobs.py begin_generate), exports it to the
exports folder, and, if chosen, sends it to Station Server, emails it
(engine/week_email.py) and tells the phone how it went, well or not
(engine/week_notify.py). Each run is recorded on the station
(engine.schedule.record) with what it did and any problem, for the
station's page.

Run now (the station's page) runs a station's schedule straight away,
without changing when it next runs by itself.

Nothing is asked of anyone: a week is made from the station's rules
alone, and a week that's there already isn't made again (it's exported,
sent and emailed as it is).
"""
from __future__ import annotations

import logging
import random
import threading
from contextlib import contextmanager
import time
import uuid
from datetime import datetime
from typing import Any, Callable

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker
from station_appkit import mail, ntfy

from api.job_runner import JobsPaused, JobStartConflict, JobStore
from engine import schedule as sched
from engine import stationserver
from engine import week_email, week_notify
from engine.exporter import export_playlist, export_playlist_to_disk
from engine.models import Playlist, Station
from engine.template import TemplateError, parse_template

logger = logging.getLogger(__name__)

TICK = 30  # seconds between looks at the schedules
JOB_WAIT = 30 * 60  # the longest a week may take to generate
MISSING_KEPT = 3  # songs Station Server couldn't find, kept on the run to show


def now_local() -> datetime:
    return datetime.now().astimezone()


class RunFailed(Exception):
    """No week was made; the message says why, for the station's page."""


class Busy(RunFailed):
    """The station was generating a week (by hand) already, or Studio is
    quitting: a scheduled run tries again at the next look (after Studio
    starts again, say), rather than miss its week."""


def next_week_here(db: Session, station: Station) -> int:
    """The week after the newest one generated here (week 1 for none):
    the week a schedule set to "next" makes, as Generate next week does."""
    newest = db.query(func.max(Playlist.week)).filter(Playlist.station_id == station.id).scalar()
    return (newest or 0) + 1


def _week_no(file: str | None) -> int | None:
    stem = (file or "").removesuffix(".xml")
    return int(stem) if stem.isdigit() else None


class Scheduler:
    def __init__(self, session_factory: sessionmaker, job_store: JobStore,
                 clock: Callable[[], datetime] = now_local, tick: float = TICK,
                 poll: float = 0.5) -> None:
        self.session_factory = session_factory
        self.job_store = job_store
        self.clock = clock
        self.tick = tick
        self.poll = poll
        self._lock = threading.Lock()
        self._running: dict[str, str] = {}  # slug -> what's under way, for the page
        self._paused = False  # while Studio's restored from a backup
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.me = uuid.uuid4().hex  # which Studio holds the schedules (engine.schedule.hold)

    # ---- the thread --------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="scheduled-weeks", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(5)
            self._thread = None
            try:
                with self.session_factory() as db:
                    sched.let_go(db, self.me)
            except Exception:  # quitting anyway: it lapses by itself
                logger.warning("Couldn't let go of the schedules", exc_info=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_due()
            except Exception:  # never let one bad look stop the next
                logger.exception("Looking at the schedules failed")
            self._stop.wait(self.tick)

    def run_due(self) -> list[dict]:
        """Run every schedule whose time has come; returns their runs."""
        seen = self.clock()
        with self._lock:
            if self._paused:  # being restored: the next look, after
                return []
        with self.session_factory() as db:
            if not sched.hold(db, self.me, seen):
                return []  # another Studio on this database runs them
            ready = sched.due(db, seen)
        # One after another: a station's run waiting for another's isn't late.
        return [self.run(d.slug, due=d.at, missed=d.missed, seen=seen) for d in ready if not self._stop.is_set()]

    # ---- one run ------------------------------------------------------------------

    @contextmanager
    def paused(self):
        """While Studio is restored from a backup (api/routers/backup.py):
        no schedule runs; a scheduled time waits for the next look after.
        Raises Busy itself, without pausing, when one's under way: that
        has to finish first. Checked and set together, so none can start
        in between."""
        with self._lock:
            if self._running or self._paused:
                raise Busy("A scheduled week is being made: try again when it's done.")
            self._paused = True
        try:
            yield
        finally:
            with self._lock:
                self._paused = False

    def running(self, slug: str) -> str | None:
        with self._lock:
            return self._running.get(slug)

    def run_now(self, slug: str) -> bool:
        """Run `slug`'s schedule straight away, in the background. False
        when it's running already."""
        with self._lock:
            if slug in self._running or self._paused:
                return False
            self._running[slug] = "Starting"
        threading.Thread(target=self.run, args=(slug,), kwargs={"claimed": True},
                         name=f"run-{slug}", daemon=True).start()
        return True

    def run(self, slug: str, *, due: datetime | None = None, missed: int = 0,
            seen: datetime | None = None, claimed: bool = False) -> dict:
        """Run `slug`'s schedule: for its time `due` (and `missed` earlier
        ones, found by the look at `seen`), or by hand (due None). Records
        and returns the run; {} when there's nothing to record (it runs at
        the next look instead)."""
        if not claimed:
            with self._lock:
                if self._paused:  # being restored: its time waits for the next look
                    return {}
                if slug in self._running:
                    # Run now is making it already: this time is dealt with.
                    with self.session_factory() as db:
                        sched.record(db, slug, self._skipped(due, missed, "It was being made by hand then."), due)
                    return {}
                self._running[slug] = "Starting"
        started = self.clock()
        run: dict[str, Any] = {
            "at": started.isoformat(timespec="seconds"),
            "due": due.isoformat(timespec="seconds") if due else None,
            "by": "schedule" if due else "hand",
            "late": bool(due and sched.late(due, seen or started)),
            "missed": missed,
            "week": None, "playlist_id": None, "made": False, "status": "failed", "message": "",
            "exported": None, "sent": None, "emailed": None, "notified": None, "problems": [],
        }
        schedule: sched.Schedule | None = None
        try:
            with self.session_factory() as db:
                station = db.query(Station).filter(Station.slug == slug).first()
                if station is None:  # deleted: it goes, with its schedule
                    sched.forget(db, slug)
                    return run
                schedule = sched.get(db, slug)
                self._make(db, station, schedule, run)
        except Busy as exc:
            if due is not None:  # its time isn't dealt with: the next look runs it
                with self._lock:
                    self._running.pop(slug, None)
                logger.info("Scheduled week for %s waits: %s", slug, exc)
                return {}
            run["status"], run["message"] = "failed", str(exc)
        except RunFailed as exc:
            run["status"], run["message"] = "failed", str(exc)
        except Exception as exc:  # recorded, never raised into the thread
            logger.exception("The scheduled week for %s failed", slug)
            run["status"], run["message"] = "failed", f"Something went wrong: {exc}"
        finally:
            with self._lock:
                self._running.pop(slug, None)
        run["finished"] = self.clock().isoformat(timespec="seconds")
        with self.session_factory() as db:
            station = db.query(Station).filter(Station.slug == slug).first()
            if station is not None:
                if schedule is not None and schedule.notify:
                    self._keep_holding(run)
                    self._notify(db, station, run)
                sched.record(db, slug, run, due)
        level = logging.INFO if run["status"] in ("ok", "skipped") else logging.WARNING
        logger.log(level, "Scheduled week for %s: %s %s", slug, run["status"], run["message"])
        return run

    def _skipped(self, due: datetime | None, missed: int, message: str) -> dict:
        at = self.clock()
        return {"at": at.isoformat(timespec="seconds"), "due": due.isoformat(timespec="seconds") if due else None,
                "by": "schedule" if due else "hand", "late": False, "missed": missed, "week": None,
                "playlist_id": None, "made": False, "status": "skipped", "message": message, "exported": None, "sent": None,
                "emailed": None, "notified": None, "problems": []}

    def _say(self, slug: str, doing: str) -> None:
        with self._lock:
            self._running[slug] = doing

    def _make(self, db: Session, station: Station, schedule: sched.Schedule, run: dict) -> None:
        week = self._which_week(db, station, schedule)
        run["week"] = week
        there = db.query(Playlist).filter_by(station_id=station.id, week=week).first()
        if there is not None:
            # Never made again (it may have been edited), but still exported
            # and sent: Station Server may be waiting for it.
            run["playlist_id"], run["made"] = there.id, False
            run["status"], run["message"] = "ok", f"Week {week} was there already, so it wasn't made again."
            self._deliver(db, station, schedule, run)
            return
        playlist_id = self._generate(db, station, week)
        run["playlist_id"], run["made"] = playlist_id, True
        run["status"], run["message"] = "ok", f"Week {week} made."
        self._deliver(db, station, schedule, run)

    def _generate(self, db: Session, station: Station, week: int) -> int:
        """Make the week as the Generate button does; returns its playlist."""
        slug = station.slug
        # Imported here: the router imports the app's dependencies.
        from api.routers.jobs import begin_generate

        seed = None
        try:
            if parse_template(station.template).rng == "on":
                seed = random.randrange(2**31)  # a new week's own, as Generate next week picks
        except TemplateError as exc:
            raise RunFailed(f"The station's rules can't be read: {exc}")
        self._say(slug, f"Generating week {week}")
        try:
            job_id = begin_generate(db, station, week=week, seed=seed,
                                    session_factory=self.session_factory, job_store=self.job_store)
        except JobStartConflict:
            raise Busy("A week was being generated for this station already, so this one wasn't.")
        except JobsPaused as exc:  # Studio's being restored from a backup
            raise Busy(str(exc))
        except HTTPException as exc:
            raise RunFailed(str(exc.detail))
        snap = self._wait(job_id)
        if snap is None and self._stop.is_set():
            raise Busy(f"Studio quit before week {week} was made.")
        if snap is None:
            raise RunFailed(f"Generating week {week} took too long, or stopped.")
        if snap.status == "cancelled":
            raise RunFailed(f"Generating week {week} was stopped.")
        if snap.status != "done" or not snap.result:
            said = (snap.error or {}).get("message") or "it stopped"
            raise RunFailed(f"Week {week} couldn't be generated: {said}")
        db.commit()  # see what the job saved, in a session of its own
        return snap.result["playlist_id"]

    def _deliver(self, db: Session, station: Station, schedule: sched.Schedule, run: dict) -> None:
        """Export the run's week, and send it to Station Server if chosen."""
        slug, week, playlist_id = station.slug, run["week"], run["playlist_id"]
        self._say(slug, f"Exporting week {week}")
        try:
            path = export_playlist_to_disk(db, playlist_id)
            run["exported"] = str(path)
        except (OSError, ValueError) as exc:
            run["problems"].append(f"It couldn't be exported to the exports folder: {exc}")
            path = None

        target = stationserver.target(db, slug)
        if schedule.send or target["auto"]:
            self._say(slug, f"Sending week {week} to Station Server")
            self._keep_holding(run)
            if not target["station"]:
                run["problems"].append("It wasn't sent to Station Server: choose which station there this one feeds, "
                                       "on this page.")
            else:
                try:
                    answer = stationserver.send_week(db, playlist_id, path.read_bytes() if path is not None else None)
                    missing = answer.get("missing") if isinstance(answer.get("missing"), list) else []
                    run["sent"] = {**answer, "missing": missing[:MISSING_KEPT]}
                except stationserver.LinkError as exc:
                    run["problems"].append(f"It wasn't sent to Station Server: {exc}")
        if schedule.email:
            self._keep_holding(run)
            self._email(db, station, run, path)
        if run["problems"]:
            run["status"] = "problem"

    def _email(self, db: Session, station: Station, run: dict, path) -> None:
        """Email the week (engine/week_email.py): last, so the email says
        how exporting and sending went."""
        settings = week_email.load(db)
        if not settings.ready:
            run["problems"].append("It wasn't emailed: set up email in Settings › Email first.")
            return
        self._say(station.slug, f"Emailing week {run['week']}")
        try:
            data = path.read_bytes() if path is not None else export_playlist(db, run["playlist_id"])
            subject, body = week_email.week_email(db, station, run)
            # What goes wrong emailing goes in the run, not the email.
            week_email.send(settings, subject, body,
                            [mail.Attachment(f"{run['week']:03d}.xml", data, "application/xml")])
            run["emailed"] = settings.to
        except Exception as exc:  # the mail server's, or the network's, in words
            run["problems"].append(f"It wasn't emailed: {mail.explain(exc, settings.server())}")

    def _keep_holding(self, run: dict) -> None:
        """Before each step that waits on another computer (Station Server,
        the mail server, ntfy: up to half a minute each), say this Studio
        is still running the schedules, as _wait does while the week is
        made, so the job isn't taken over mid-run and the week made twice."""
        if run.get("by") != "schedule":  # by hand: not running the schedules
            return
        with self.session_factory() as db:
            sched.hold(db, self.me, self.clock())

    def _notify(self, db: Session, station: Station, run: dict) -> None:
        """Tell the phone how the run went (engine/week_notify.py), however
        it went: after everything else, so it says all of it."""
        topic = week_notify.load(db)
        if not topic:
            self._problem(run, "Your phone wasn't told: set up phone notifications in Settings › Phone first.")
            return
        try:
            title, message, priority, tags = week_notify.week_notification(station, run)
            week_notify.send(topic, title, message, priority=priority, tags=tags)
            run["notified"] = topic
        except Exception as exc:  # the notification server's, or the network's, in words
            self._problem(run, f"Your phone wasn't told: {ntfy.explain(exc, topic)}")

    @staticmethod
    def _problem(run: dict, problem: str) -> None:
        run["problems"].append(problem)
        if run["status"] == "ok":
            run["status"] = "problem"

    def _which_week(self, db: Session, station: Station, schedule: sched.Schedule) -> int:
        if schedule.week == "after_on_air":
            target = stationserver.target(db, station.slug)
            if not target["station"]:
                raise RunFailed("It makes the week after Station Server's on air, but this station doesn't feed "
                                "a Station Server station: choose one on this page.")
            self._say(station.slug, "Asking Station Server what's on air")
            got = stationserver.status(db)
            if not got.get("connected"):
                raise RunFailed(f"Station Server didn't answer, so it isn't known which week is on air there"
                                f"{': ' + got['error'] if got.get('error') else ''}.")
            row = next((r for r in got.get("stations", []) if r.get("id") == target["station"]), None)
            if row is None:
                raise RunFailed("The Station Server station this one feeds isn't there any more: choose another "
                                "on this page.")
            on = _week_no(row.get("week"))
            if on is None:
                raise RunFailed(f"{row.get('name') or 'That station'} on Station Server has no week on air, so it "
                                "isn't known which week comes next.")
            return on + 1
        return next_week_here(db, station)

    def _wait(self, job_id: str):
        end = time.monotonic() + JOB_WAIT
        renew = time.monotonic() + sched.LEASE_FOR.total_seconds() / 3
        while time.monotonic() < end and not self._stop.is_set():
            snap = self.job_store.get(job_id)
            if snap is None or snap.status in ("done", "error", "cancelled"):
                return snap
            if time.monotonic() > renew:  # still running the schedules: a long week isn't a quit
                with self.session_factory() as db:
                    sched.hold(db, self.me, self.clock())
                renew = time.monotonic() + sched.LEASE_FOR.total_seconds() / 3
            time.sleep(self.poll)
        return None


_SINGLETON: Scheduler | None = None


def get_scheduler() -> Scheduler:
    """The app's scheduler (made on first use; started by the lifespan).
    Tests override it through FastAPI's dependency overrides."""
    global _SINGLETON
    if _SINGLETON is None:  # pragma: no cover - the running app's
        from api.deps import get_session_factory
        from api.job_runner import get_job_store

        _SINGLETON = Scheduler(get_session_factory(), get_job_store())
    return _SINGLETON
