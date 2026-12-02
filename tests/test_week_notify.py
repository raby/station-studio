"""Telling the phone how scheduled weeks went: Settings › Phone
(engine/week_notify.py, api/routers/phone_settings.py), and each run's
notification (api/scheduler.py), through station_appkit.ntfy."""
from __future__ import annotations

import io
import json
import socket
import urllib.error
from email.message import Message

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from engine import schedule as sched
from engine import stationserver, week_email, week_notify
from engine.models import Station
from station_appkit import ntfy
from tests.test_scheduler import link, world  # noqa: F401 - the fixture

TOPIC = "https://ntfy.sh/rebirth-k7m2q"


class Phone:
    """The ntfy server, as far as urlopen goes: keeps what's posted."""

    def __init__(self):
        self.got: list[dict] = []
        self.fail: Exception | None = None

    def __call__(self, req, timeout=None):
        if self.fail:
            raise self.fail
        self.got.append({"url": req.full_url, "agent": req.get_header("User-agent"), **json.loads(req.data)})
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


@pytest.fixture
def phone(monkeypatch):
    fake = Phone()
    monkeypatch.setattr(ntfy, "urlopen", fake)
    return fake


def set_topic(Session, topic=TOPIC):
    with Session() as db:
        week_notify.save(db, topic)


def schedule(Session, clock, **kw):
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, notify=True, **kw), clock())


def test_the_topic_is_checked_and_kept(world):  # noqa: F811
    Session, *_ = world
    with Session() as db:
        assert week_notify.load(db) == ""
        week_notify.save(db, week_notify.clean(f"  {TOPIC} "))
        assert week_notify.load(db) == TOPIC
        assert week_notify.clean("") == "" and week_notify.clean(None) == ""
        with pytest.raises(ValueError, match="https://ntfy.sh/your-topic-name"):
            week_notify.clean("ntfy.sh/rebirth")


@pytest.mark.parametrize("value", ['{"ntfy": 5}', '["x"]', '{"ntfy"', ""])
def test_an_unreadable_topic_is_as_if_none(world, value):  # noqa: F811
    Session, *_ = world
    with Session() as db:
        db.add(week_notify.Config(key=week_notify.CONFIG_KEY, value=value))
        db.commit()
        assert week_notify.load(db) == ""


@pytest.fixture
def page(world):  # noqa: F811
    Session, *_ = world

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = db
    try:
        yield TestClient(app, base_url="http://localhost")
    finally:
        app.dependency_overrides.clear()


def test_settings_page_keeps_the_topic_and_sends_a_test(page, phone):
    assert page.get("/api/phone").json() == {"ntfy": ""}
    r = page.post("/api/phone/test")
    assert r.status_code == 400 and "first" in r.json()["detail"]
    assert page.put("/api/phone", json={"ntfy": "rebirth"}).status_code == 400
    assert page.put("/api/phone", json={"ntfy": f" {TOPIC}"}).json() == {"ntfy": TOPIC}
    assert page.get("/api/phone").json() == {"ntfy": TOPIC}
    r = page.post("/api/phone/test")
    assert r.status_code == 200 and r.json() == {"sent": TOPIC}
    [got] = phone.got
    assert got["url"] == "https://ntfy.sh/" and got["topic"] == "rebirth-k7m2q"
    assert got["title"] == "Station Studio test" and got["agent"].startswith("station-studio/")
    phone.fail = urllib.error.URLError(socket.gaierror(-2, "Name or service not known"))
    r = page.post("/api/phone/test")
    assert r.status_code == 400 and r.json()["detail"].startswith("There's no server called ntfy.sh")
    assert page.put("/api/phone", json={"ntfy": ""}).json() == {"ntfy": ""}  # off


def test_a_week_that_went_well_tells_the_phone_quietly(world, phone):  # noqa: F811
    Session, scheduler, clock, tmp = world
    set_topic(Session)
    schedule(Session, clock)
    run = scheduler.run("ts")
    assert run["status"] == "ok" and run["notified"] == TOPIC and run["problems"] == []
    [got] = phone.got
    assert got["title"] == "Test: week 1"
    assert got["message"] == "Week 1 made and exported."
    assert got["priority"] == 3 and got["tags"] == ["white_check_mark"]
    with Session() as db:
        assert sched.runs(db, "ts")[0]["notified"] == TOPIC  # recorded with it


def test_not_chosen_no_notification(world, phone):  # noqa: F811
    Session, scheduler, clock, tmp = world
    set_topic(Session)
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True), clock())
    run = scheduler.run("ts")
    assert run["status"] == "ok" and run["notified"] is None and phone.got == []


def test_the_notification_says_what_was_done_and_went_wrong(world, phone, monkeypatch):  # noqa: F811
    Session, scheduler, clock, tmp = world
    set_topic(Session)
    link(Session)
    with Session() as db:
        week_email.save(db, week_email.clean({"to": "rob@example.com", "host": "smtp.example.com"},
                                             week_email.load(db)))
    schedule(Session, clock, send=True, email=True)
    monkeypatch.setattr(stationserver, "send_week",
                        lambda db, pid, body=None: {"station": "studio-a", "tracks": 98, "missing_count": 2})
    monkeypatch.setattr(week_email, "send", lambda *a, **k: None)
    scheduler.run("ts")
    assert phone.got[-1]["message"] == ("Week 1 made, exported, sent to Station Server (2 songs not found there) "
                                       "and emailed to rob@example.com.")

    def refuse(db, pid, body=None):
        raise stationserver.LinkError("Station Server didn't answer at 192.168.1.20:8772")

    monkeypatch.setattr(stationserver, "send_week", refuse)
    run = scheduler.run("ts")
    assert run["status"] == "problem" and run["notified"] == TOPIC
    got = phone.got[-1]
    assert got["title"] == "Test: week 2" and got["priority"] == 4 and got["tags"] == ["warning"]
    assert got["message"] == ("Week 2 made, exported and emailed to rob@example.com.\n\n"
                              "• It wasn't sent to Station Server: Station Server didn't answer at 192.168.1.20:8772")


def test_a_week_that_couldnt_be_made_tells_the_phone_loudly(world, phone):  # noqa: F811
    Session, scheduler, clock, tmp = world
    set_topic(Session)
    schedule(Session, clock)
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        template = dict(station.template)
        template["sources"] = [{"name": "Gone", "colour": "#abc", "role": "content"}]
        template["layout"] = {**template["layout"], "flat_slots": [
            {"source": "Gone", "strategy": "sequential", "size": 1, "cursor_id": "C"}]}
        station.template = template
        db.commit()
    run = scheduler.run("ts")
    assert run["status"] == "failed" and run["notified"] == TOPIC
    [got] = phone.got
    assert got["title"] == "Test: week 1 wasn't made"
    assert "Gone" in got["message"] and got["message"] == run["message"]
    assert got["priority"] == 4 and got["tags"] == ["x"]


def test_a_phone_that_cant_be_told_is_a_problem_but_the_week_stays(world, phone):  # noqa: F811
    Session, scheduler, clock, tmp = world
    schedule(Session, clock)
    run = scheduler.run("ts")  # no topic yet
    assert run["status"] == "problem" and run["week"] == 1 and run["exported"] and run["notified"] is None
    assert run["problems"] == ["Your phone wasn't told: set up phone notifications in Settings › Phone first."]
    set_topic(Session)
    with urllib.error.HTTPError(TOPIC, 429, "Too Many Requests", Message(), io.BytesIO(b"")) as phone.fail:
        run = scheduler.run("ts")
    assert run["status"] == "problem" and run["week"] == 2 and run["notified"] is None
    assert run["problems"] == ["Your phone wasn't told: ntfy.sh is turning notifications away, as too many "
                               "were sent: try again later."]
    with Session() as db:
        assert sched.runs(db, "ts")[0]["problems"] == run["problems"]


def test_a_failed_week_that_cant_tell_the_phone_stays_failed(world, phone):  # noqa: F811
    Session, scheduler, clock, tmp = world
    schedule(Session, clock)
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        station.template = {**station.template, "sources": []}
        db.commit()
    run = scheduler.run("ts")
    assert run["status"] == "failed"
    assert run["problems"] == ["Your phone wasn't told: set up phone notifications in Settings › Phone first."]


@pytest.mark.parametrize("run, title, message", [
    ({"week": None, "status": "failed", "message": "Station Server didn't answer."}, "Rebirth: the week wasn't made",
     "Station Server didn't answer."),
    ({"week": 4, "playlist_id": 9, "status": "failed", "message": "Something went wrong: disk"}, "Rebirth: week 4",
     "Something went wrong: disk"),
    ({"week": 4, "made": False, "status": "ok", "exported": "/x/004.xml"}, "Rebirth: week 4",
     "Week 4 was there already and exported."),
    ({"week": 4, "made": True, "status": "ok", "late": True}, "Rebirth: week 4",
     "Week 4 made.\nIt ran late: Studio wasn't running at its time, or the computer was asleep."),
])
def test_week_notification_words(run, title, message):
    got_title, got_message, *_ = week_notify.week_notification(Station(name="Rebirth", slug="r"), run)
    assert (got_title, got_message) == (title, message)


def test_a_scheduled_run_keeps_holding_the_schedules_while_it_delivers(world, phone, monkeypatch):  # noqa: F811
    """Station Server, the mail server and ntfy can each take a while: the
    lease is renewed before each, so another Studio on this database
    doesn't take the schedules over mid-run and make the week again."""
    Session, scheduler, clock, tmp = world
    set_topic(Session)
    link(Session)
    with Session() as db:
        week_email.save(db, week_email.clean({"to": "rob@example.com", "host": "smtp.example.com"},
                                             week_email.load(db)))
    schedule(Session, clock, send=True, email=True)
    steps: list[str] = []
    real_hold = sched.hold
    monkeypatch.setattr(sched, "hold", lambda db, me, now: steps.append("hold") or real_hold(db, me, now))
    monkeypatch.setattr(stationserver, "send_week", lambda db, pid, body=None: steps.append("send") or {"tracks": 1})
    monkeypatch.setattr(week_email, "send", lambda *a, **k: steps.append("email"))
    monkeypatch.setattr(ntfy, "urlopen", lambda req, timeout=None: steps.append("notify") or phone)
    scheduler.run("ts", due=clock())
    assert steps == ["hold", "send", "hold", "email", "hold", "notify"]
    steps.clear()
    scheduler.run("ts")  # by hand: this Studio isn't running the schedules for it
    assert steps == ["send", "email", "notify"]
