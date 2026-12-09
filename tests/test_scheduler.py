"""Scheduled weeks, run (api/scheduler.py) and on the station's page
(api/routers/schedule.py): a week made by itself as the Generate button
makes it, exported, sent to Station Server when chosen, and each run
recorded with what it did and anything that went wrong."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db, get_session_factory
from api.job_runner import JobStartConflict, JobStore, get_job_store
from api.main import app
from api.scheduler import Scheduler, get_scheduler
from engine import schedule as sched
from engine import stationserver
from engine.database import make_engine, make_sessionmaker
from engine.models import Base, Config, Playlist, Station
from tests.test_jobs_api import _seed_station_with_pool


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/London")
    time.tzset()
    engine = make_engine(f"sqlite:///{tmp_path}/scheduler.db")
    Base.metadata.create_all(engine)
    Session = make_sessionmaker(engine)
    _seed_station_with_pool(Session, slug="ts")
    with Session() as db:
        db.add(Config(key="playlist_output_dir", value=str(tmp_path / "exports")))
        db.commit()
    store = JobStore()
    clock = Clock(datetime(2026, 12, 2, 12, 0).astimezone())
    scheduler = Scheduler(Session, store, clock=clock, poll=0.01)
    yield Session, scheduler, clock, tmp_path
    for job in list(store._jobs.values()):
        if job.thread is not None:
            job.thread.join(10)
    engine.dispose()
    monkeypatch.undo()
    time.tzset()


def weeks(Session) -> list[int]:
    with Session() as db:
        return sorted(w for (w,) in db.query(Playlist.week).all())


def link(Session, *, station="studio-a", auto=False, address="192.168.1.20:8772") -> None:
    with Session() as db:
        stationserver.save(db, {"address": address, "code": "k7m2", "stations": {"ts": {"station": station, "auto": auto}}})


def test_the_next_week_is_made_and_exported(world):
    Session, scheduler, clock, tmp = world
    run = scheduler.run("ts")
    assert run["status"] == "ok" and run["week"] == 1 and run["by"] == "hand" and run["made"] is True
    assert run["message"] == "Week 1 made."
    assert run["exported"] == str(tmp / "exports" / "ts" / "001.xml")
    assert (tmp / "exports" / "ts" / "001.xml").read_bytes().startswith(b"<?xml")
    assert run["sent"] is None and run["problems"] == []
    assert scheduler.run("ts")["week"] == 2  # then the one after the newest
    assert weeks(Session) == [1, 2]
    with Session() as db:
        assert [r["week"] for r in sched.runs(db, "ts")] == [2, 1]


def test_a_scheduled_week_is_the_same_as_one_made_by_hand(world, tmp_path_factory, monkeypatch):
    """The same job as the Generate button (begin_generate): the same
    songs, the cursors moved on the same."""
    Session, scheduler, clock, tmp = world
    scheduler.run("ts")
    with Session() as db:
        by_schedule = [(e.position, e.track.persistent_id) for e in
                       db.query(Playlist).filter_by(week=1).one().entries]
    other = tmp_path_factory.mktemp("by-hand")
    monkeypatch.setenv("STATION_STUDIO_DB_URL", f"sqlite:///{other}/hand.db")
    monkeypatch.setenv("STATION_STUDIO_SKIP_AUTO_SEED", "1")  # nor the app's own scheduler
    engine = make_engine(f"sqlite:///{other}/hand.db")
    Base.metadata.create_all(engine)
    Hand = make_sessionmaker(engine)
    _seed_station_with_pool(Hand, slug="ts")
    store = JobStore()

    def db():
        s = Hand()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides.update({get_db: db, get_session_factory: lambda: Hand, get_job_store: lambda: store})
    try:
        with TestClient(app, base_url="http://localhost") as client:
            job = client.post("/api/stations/ts/jobs/generate", json={"week": 1}).json()["job_id"]
            for _ in range(500):
                if client.get(f"/api/jobs/{job}").json()["status"] == "done":
                    break
                time.sleep(0.01)
    finally:
        app.dependency_overrides.clear()
    with Hand() as h:
        by_hand = [(e.position, e.track.persistent_id) for e in h.query(Playlist).filter_by(week=1).one().entries]
    engine.dispose()
    assert by_schedule == by_hand and by_schedule


def test_a_week_thats_there_already_isnt_made_again_but_is_sent(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    scheduler.run("ts")
    with Session() as db:
        playlist = db.query(Playlist).filter_by(week=1).one()
        made_at, playlist_id = playlist.generated_at, playlist.id
    (tmp / "exports" / "ts" / "001.xml").unlink()
    link(Session)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, week="after_on_air", send=True), clock())
    monkeypatch.setattr(stationserver, "status", lambda db: {
        "connected": True, "stations": [{"id": "studio-a", "name": "Studio A", "week": "000.xml"}]})
    sent = []
    monkeypatch.setattr(stationserver, "send_week", lambda db, pid, body=None: sent.append(pid) or {"tracks": 3})
    run = scheduler.run("ts")
    assert run["status"] == "ok" and run["week"] == 1 and run["made"] is False
    assert run["message"] == "Week 1 was there already, so it wasn't made again."
    assert run["playlist_id"] == playlist_id and sent == [playlist_id]  # Station Server may be waiting for it
    assert (tmp / "exports" / "ts" / "001.xml").exists()
    assert weeks(Session) == [1]
    with Session() as db:
        assert db.query(Playlist).filter_by(week=1).one().generated_at == made_at  # not made again


def test_the_week_after_station_servers_on_air(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    link(Session)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, week="after_on_air"), clock())
    monkeypatch.setattr(stationserver, "status", lambda db: {
        "connected": True, "stations": [{"id": "other", "week": "009.xml"},
                                        {"id": "studio-a", "name": "Studio A", "week": "004.xml"}]})
    assert scheduler.run("ts")["week"] == 5
    assert weeks(Session) == [5]


@pytest.mark.parametrize("status, target, says", [
    ({"connected": False, "error": "it didn't answer"}, "studio-a",
     "Station Server didn't answer, so it isn't known which week is on air there: it didn't answer."),
    ({"connected": True, "stations": []}, "studio-a", "The Station Server station this one feeds isn't there any more"),
    ({"connected": True, "stations": [{"id": "studio-a", "name": "Studio A", "week": None}]}, "studio-a",
     "Studio A on Station Server has no week on air"),
    ({"connected": True, "stations": []}, "", "this station doesn't feed a Station Server station"),
])
def test_without_station_servers_week_no_week_is_made(world, monkeypatch, status, target, says):
    Session, scheduler, clock, tmp = world
    link(Session, station=target)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, week="after_on_air"), clock())
    monkeypatch.setattr(stationserver, "status", lambda db: status)
    run = scheduler.run("ts")
    assert run["status"] == "failed" and says in run["message"]
    assert weeks(Session) == []


def test_sent_to_station_server_when_chosen(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    link(Session)
    sent = []
    monkeypatch.setattr(stationserver, "send_week", lambda db, pid, body=None: sent.append((pid, body)) or {
        "station": "Studio A", "week": "001.xml", "tracks": 3, "missing_count": 5,
        "missing": [{"artist": "A", "title": str(n)} for n in range(5)], "when": "next"})
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, send=False), clock())
    assert scheduler.run("ts")["sent"] is None and sent == []  # not chosen
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, send=True), clock())
    run = scheduler.run("ts")
    assert run["status"] == "ok" and len(sent) == 1
    assert sent[0][1] == (tmp / "exports" / "ts" / "002.xml").read_bytes()  # the file it exported
    assert run["sent"]["tracks"] == 3 and len(run["sent"]["missing"]) == 3  # a few kept, to show


def test_export_to_disks_send_sends_scheduled_weeks_too(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    link(Session, auto=True)
    sent = []
    monkeypatch.setattr(stationserver, "send_week", lambda db, pid, body=None: sent.append(pid) or {"tracks": 1})
    scheduler.run("ts")
    assert len(sent) == 1


def test_sending_that_fails_is_a_problem_but_the_week_stays(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    link(Session)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, send=True), clock())

    def refuse(db, pid, body=None):
        raise stationserver.LinkError("Station Server didn't answer at 192.168.1.20:8772")

    monkeypatch.setattr(stationserver, "send_week", refuse)
    run = scheduler.run("ts")
    assert run["status"] == "problem" and run["week"] == 1 and run["exported"]
    assert run["problems"] == ["It wasn't sent to Station Server: Station Server didn't answer at 192.168.1.20:8772"]
    link(Session, station="")
    run = scheduler.run("ts")
    assert run["problems"] == ["It wasn't sent to Station Server: choose which station there this one feeds, "
                               "on this page."]


def test_export_that_fails_is_a_problem(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    import api.scheduler as module

    def full(db, pid):
        raise OSError("No space left on device")

    monkeypatch.setattr(module, "export_playlist_to_disk", full)
    run = scheduler.run("ts")
    assert run["status"] == "problem" and weeks(Session) == [1]
    assert run["problems"] == ["It couldn't be exported to the exports folder: No space left on device"]


def test_a_station_that_cant_generate_says_why(world):
    Session, scheduler, clock, tmp = world
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        template = dict(station.template)
        template["sources"] = [{"name": "Gone", "colour": "#abc", "role": "content"}]
        template["layout"] = {**template["layout"], "flat_slots": [
            {"source": "Gone", "strategy": "sequential", "size": 1, "cursor_id": "C"}]}
        station.template = template
        db.commit()
    run = scheduler.run("ts")
    assert run["status"] == "failed" and "Gone" in run["message"]
    assert weeks(Session) == []


def test_its_time_coming_round_runs_it_and_says_when_it_ran_late(world):
    Session, scheduler, clock, tmp = world
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00"), clock())
    assert scheduler.run_due() == []
    clock.at = datetime(2026, 12, 6, 19, 0, 20).astimezone()
    [run] = scheduler.run_due()
    assert run["by"] == "schedule" and run["due"].startswith("2026-12-06T19:00") and not run["late"]
    assert scheduler.run_due() == []  # once
    # Studio closed for the next two Sundays: one week, when it starts again.
    clock.at = datetime(2026, 12, 21, 8, 0).astimezone()
    [run] = scheduler.run_due()
    assert run["late"] and run["missed"] == 1 and run["due"].startswith("2026-12-20T19:00")
    assert weeks(Session) == [1, 2]


def test_run_now_runs_in_the_background_once_at_a_time(world):
    Session, scheduler, clock, tmp = world
    assert scheduler.run_now("ts") is True
    assert scheduler.run_now("ts") is False  # under way
    for _ in range(500):
        if scheduler.running("ts") is None:
            break
        time.sleep(0.01)
    assert weeks(Session) == [1]
    # Its time coming round while Run now makes a week: dealt with, not run twice.
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00"), clock())
    scheduler._running["ts"] = "Generating week 2"
    due = datetime(2026, 12, 6, 19, 0).astimezone()
    assert scheduler.run("ts", due=due) == {}
    with Session() as db:
        assert sched.runs(db, "ts")[0]["status"] == "skipped" and sched.handled(db, "ts") == due


def test_a_deleted_station_is_forgotten(world):
    Session, scheduler, clock, tmp = world
    with Session() as db:
        sched.save(db, "gone", sched.Schedule(on=True), clock())
    scheduler.run("gone")
    with Session() as db:
        assert "gone" not in sched.load_all(db) and sched.runs(db, "gone") == []


def test_the_scheduler_thread_starts_and_stops(world):
    Session, scheduler, clock, tmp = world
    scheduler.tick = 0.01
    scheduler.start()
    scheduler.start()  # once
    time.sleep(0.05)
    scheduler.stop()
    assert scheduler._thread is None


# ---- the station's page --------------------------------------------------------------

@pytest.fixture
def page(world):
    Session, scheduler, clock, tmp = world

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides.update({get_db: db, get_scheduler: lambda: scheduler})
    try:
        yield TestClient(app, base_url="http://localhost"), world
    finally:
        app.dependency_overrides.clear()


def test_the_page_sees_and_changes_the_schedule(page):
    client, (Session, scheduler, clock, tmp) = page
    got = client.get("/api/stations/ts/schedule").json()
    assert got["schedule"] == {"on": False, "day": 6, "time": "19:00", "week": "next", "send": False, "email": False,
                               "notify": False}
    assert got["next_at"] is None and got["running"] is None and got["runs"] == []
    assert got["clock"] == {"now": "2026-12-02T12:00+00:00", "zone": "GMT"}
    got = client.put("/api/stations/ts/schedule", json={"on": True, "day": 0, "time": "07:30"}).json()
    assert got["schedule"]["on"] and got["next_at"] == "2026-12-07T07:30+00:00"
    # Which week it'll make, and when that plays (made on a Monday: that week).
    assert got["next"] == {"at": "2026-12-07T07:30+00:00", "week": 1, "plays": ["2026-12-07", "2026-12-13"]}
    with Session() as s:
        st = s.query(Station).filter_by(slug="ts").one()
        s.add_all([Playlist(station_id=st.id, week=w, trace_id=f"t-{w}") for w in (12, 13)])
        s.commit()
    assert client.get("/api/stations/ts/schedule").json()["next"]["week"] == 14  # after the newest here
    got = client.put("/api/stations/ts/schedule", json={"on": True, "day": 0, "time": "07:30",
                                                          "week": "after_on_air"}).json()
    assert got["next"]["week"] is None  # known only when Station Server's asked, then
    got = client.put("/api/stations/ts/schedule", json={"on": True, "day": 2, "time": "19:00"}).json()
    assert got["next"]["plays"] is None  # a Wednesday: depends on Station Server's recent weeks
    assert client.put("/api/stations/ts/schedule", json={"on": False}).json()["next"] is None
    r = client.put("/api/stations/ts/schedule", json={"on": True, "time": "25:00"})
    assert r.status_code == 400 and "hours and minutes" in r.json()["detail"]
    assert client.get("/api/stations/nope/schedule").status_code == 404
    assert client.put("/api/stations/nope/schedule", json={}).status_code == 404


def test_the_page_runs_it_now(page):
    client, (Session, scheduler, clock, tmp) = page
    r = client.post("/api/stations/ts/schedule/run")
    assert r.status_code == 202
    for _ in range(500):
        got = client.get("/api/stations/ts/schedule").json()
        if got["running"] is None and got["runs"]:
            break
        time.sleep(0.01)
    assert got["runs"][0]["week"] == 1 and got["runs"][0]["status"] == "ok"
    scheduler._running["ts"] = "Generating week 2"
    assert client.post("/api/stations/ts/schedule/run").status_code == 409
    assert client.post("/api/stations/nope/schedule/run").status_code == 404


def test_deleting_the_station_forgets_its_schedule(page):
    client, (Session, scheduler, clock, tmp) = page
    client.put("/api/stations/ts/schedule", json={"on": True})
    assert client.delete("/api/stations/ts").status_code == 204
    with Session() as db:
        assert sched.load_all(db) == {}


def test_a_station_with_random_picks_gets_a_new_weeks_seed(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        station.template = {**station.template, "rng": "on"}
        db.commit()
    import api.scheduler as module
    monkeypatch.setattr(module.random, "randrange", lambda n: 424242)
    assert scheduler.run("ts")["status"] == "ok"
    with Session() as db:
        assert db.query(Playlist).filter_by(week=1).one().seed == 424242


def test_rules_that_cant_be_read_say_so(world):
    Session, scheduler, clock, tmp = world
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        station.template = {"station": "ts", "layout": "nonsense"}
        db.commit()
    run = scheduler.run("ts")
    assert run["status"] == "failed" and run["message"].startswith("The station's rules can't be read")


def test_a_week_being_generated_by_hand_already(world, monkeypatch):
    Session, scheduler, clock, tmp = world

    def busy(**kwargs):
        raise JobStartConflict("job-1")

    start = scheduler.job_store.start
    monkeypatch.setattr(scheduler.job_store, "start", busy)
    run = scheduler.run("ts")  # by hand: said
    assert run["message"] == "A week was being generated for this station already, so this one wasn't."
    # Its time come: it waits for the next look, rather than miss its week.
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00"), clock())
    clock.at = datetime(2026, 12, 6, 19, 0, 20).astimezone()
    assert scheduler.run_due() == [{}]
    assert scheduler.running("ts") is None
    monkeypatch.setattr(scheduler.job_store, "start", start)  # the hand-made week done
    [run] = scheduler.run_due()
    assert run["status"] == "ok" and run["week"] == 1


@pytest.mark.parametrize("snap, says", [
    (None, "Generating week 1 took too long, or stopped."),
    ({"status": "cancelled"}, "Generating week 1 was stopped."),
    ({"status": "error", "error": {"kind": "ValueError", "message": "no songs left"}},
     "Week 1 couldn't be generated: no songs left"),
    ({"status": "error", "error": None}, "Week 1 couldn't be generated: it stopped"),
])
def test_a_job_that_doesnt_finish_well(world, monkeypatch, snap, says):
    Session, scheduler, clock, tmp = world
    from types import SimpleNamespace
    monkeypatch.setattr(scheduler.job_store, "start", lambda **kw: "job-1")
    monkeypatch.setattr(scheduler.job_store, "get",
                        lambda job_id: None if snap is None else SimpleNamespace(**{"result": None, "error": None, **snap}))
    run = scheduler.run("ts")
    assert run["status"] == "failed" and run["message"] == says


def test_a_job_is_waited_for(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    from types import SimpleNamespace
    answers = iter([SimpleNamespace(status="running"), None])
    monkeypatch.setattr(scheduler.job_store, "start", lambda **kw: "job-1")
    monkeypatch.setattr(scheduler.job_store, "get", lambda job_id: next(answers))
    assert scheduler.run("ts")["message"] == "Generating week 1 took too long, or stopped."


def test_anything_unexpected_is_recorded_not_raised(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    import api.scheduler as module

    def broken(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(module.sched, "get", broken)
    run = scheduler.run("ts")
    assert run["status"] == "failed" and run["message"] == "Something went wrong: boom"
    assert scheduler.running("ts") is None  # free to run again


def test_one_bad_look_doesnt_stop_the_next(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    looks = []

    def look():
        looks.append(1)
        if len(looks) == 1:
            raise RuntimeError("the database was busy")
        scheduler._stop.set()
        return []

    monkeypatch.setattr(scheduler, "run_due", look)
    scheduler.tick = 0
    scheduler._loop()
    assert len(looks) == 2


def test_a_week_still_being_made_as_studio_quits_runs_again_when_it_starts(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    from types import SimpleNamespace
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00"), clock())
    clock.at = datetime(2026, 12, 6, 19, 0, 20).astimezone()
    start, get = scheduler.job_store.start, scheduler.job_store.get

    def quitting(job_id):
        scheduler._stop.set()
        return SimpleNamespace(status="running")

    monkeypatch.setattr(scheduler.job_store, "start", lambda **kw: "job-1")
    monkeypatch.setattr(scheduler.job_store, "get", quitting)
    assert scheduler.run_due() == [{}]
    with Session() as db:
        assert sched.runs(db, "ts") == []  # nothing recorded, its time not dealt with
    # Started again.
    scheduler._stop.clear()
    monkeypatch.setattr(scheduler.job_store, "start", start)
    monkeypatch.setattr(scheduler.job_store, "get", get)
    clock.at = datetime(2026, 12, 6, 19, 3).astimezone()
    [run] = scheduler.run_due()
    assert run["status"] == "ok" and run["week"] == 1 and not run["late"]


def test_waiting_for_another_stations_run_isnt_late(world):
    Session, scheduler, clock, tmp = world
    due = datetime(2026, 12, 6, 19, 0).astimezone()
    clock.at = due + timedelta(minutes=20)  # the other station's week took a while
    run = scheduler.run("ts", due=due, seen=due + timedelta(seconds=20))
    assert run["status"] == "ok" and not run["late"]


def test_the_app_runs_the_scheduler_unless_told_not_to(monkeypatch, tmp_path):
    import api.scheduler as module
    started = []

    class Fake:
        def start(self):
            started.append("start")

        def stop(self):
            started.append("stop")

    monkeypatch.setattr(module, "_SINGLETON", Fake())
    monkeypatch.setenv("STATION_STUDIO_DB_URL", f"sqlite:///{tmp_path}/app.db")
    monkeypatch.setenv("STATION_STUDIO_SCHEDULER", "on")
    with TestClient(app, base_url="http://localhost"):
        assert started == ["start"]
    assert started == ["start", "stop"]
    monkeypatch.setenv("STATION_STUDIO_SCHEDULER", "off")  # as the tests have it
    started.clear()
    with TestClient(app, base_url="http://localhost"):
        pass
    assert started == []


def test_a_second_studio_on_the_database_leaves_the_schedules_to_the_first(world):
    Session, scheduler, clock, tmp = world
    other = Scheduler(Session, JobStore(), clock=clock, poll=0.01)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00"), clock())
    assert scheduler.run_due() == []  # this one holds them now
    clock.at = datetime(2026, 12, 6, 18, 59, 50).astimezone()
    assert scheduler.run_due() == []  # still holding them, every look
    clock.at = datetime(2026, 12, 6, 19, 0, 20).astimezone()
    assert other.run_due() == []  # the first has them: no second week
    [run] = scheduler.run_due()
    assert run["week"] == 1 and weeks(Session) == [1]
    # The first quits: the other takes over at its next look.
    scheduler._thread = object.__new__(__import__("threading").Thread)
    scheduler._thread.join = lambda timeout=None: None
    scheduler.stop()
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:30"), clock())
    clock.at = datetime(2026, 12, 6, 19, 30, 20).astimezone()
    [run] = other.run_due()
    assert run["week"] == 2


def test_a_long_week_keeps_hold_of_the_schedules(world, monkeypatch):
    Session, scheduler, clock, tmp = world
    from types import SimpleNamespace
    import api.scheduler as module
    held = []
    monkeypatch.setattr(module.sched, "hold", lambda db, me, now: held.append(me) or True)
    answers = iter([SimpleNamespace(status="running")] * 3 + [None])
    monkeypatch.setattr(scheduler.job_store, "start", lambda **kw: "job-1")
    monkeypatch.setattr(scheduler.job_store, "get", lambda job_id: next(answers))
    ticks = iter([0, 0, 100, 200, 300, 400, 500, 600])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks))
    scheduler.run("ts")
    assert held and set(held) == {scheduler.me}
