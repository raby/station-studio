"""Emailing scheduled weeks: Settings › Email (engine/week_email.py,
api/routers/email_settings.py), and a schedule's week emailed with its
XML and a summary (api/scheduler.py), through station_appkit.mail."""
from __future__ import annotations

import smtplib
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from engine import schedule as sched
from engine import stationserver, week_email
from station_appkit import mail
from tests.test_scheduler import link, world  # noqa: F401 - the fixture


class Smtp:
    """The mail server, as far as smtplib.SMTP goes: keeps what's sent."""
    sent: list = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context):
        pass

    def login(self, user, password):
        if Smtp.fail:
            raise Smtp.fail

    def send_message(self, msg):
        Smtp.sent.append(msg)


@pytest.fixture
def smtp(monkeypatch):
    Smtp.sent, Smtp.fail = [], None
    monkeypatch.setattr(mail.smtplib, "SMTP", Smtp)
    return Smtp


ACCOUNT = {"to": "rob@example.com", "host": "smtp.gmail.com", "port": 587, "security": "starttls",
           "user": "rob@gmail.com", "password": "app pass"}


def test_the_account_is_checked_and_its_password_kept(world):  # noqa: F811
    Session, *_ = world
    with Session() as db:
        none = week_email.load(db)
        assert not none.ready and none.for_page()["has_password"] is False
        got = week_email.clean(ACCOUNT, none)
        week_email.save(db, got)
        kept = week_email.load(db)
        assert kept == got and kept.ready and kept.port == 587
        page = kept.for_page()
        assert "password" not in page and page["has_password"] and page["ready"]
        # The page never sees the password: blank keeps it.
        assert week_email.clean({**ACCOUNT, "password": ""}, kept).password == "app pass"
        # No user name: no password either (a server that doesn't ask).
        assert week_email.clean({**ACCOUNT, "user": ""}, kept).password == ""
        # All blank: off.
        assert not week_email.clean({"to": "", "host": ""}, kept).ready
        for bad, says in (({**ACCOUNT, "host": ""}, "enter the mail server"), ({**ACCOUNT, "to": "rob"}, "isn't an email"),
                          ({**ACCOUNT, "port": "x"}, "a number like 587"), ({**ACCOUNT, "to": ""}, "address to send to")):
            with pytest.raises(ValueError, match=says):
                week_email.clean(bad, kept)


def test_an_unreadable_account_is_as_if_none(world):  # noqa: F811
    Session, *_ = world
    with Session() as db:
        db.add(week_email.Config(key=week_email.CONFIG_KEY, value='{"to": 5, "nonsense": 1, "port": "x"'))
        db.commit()
        assert week_email.load(db) == week_email.EmailSettings()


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


def test_settings_page_keeps_the_account_and_sends_a_test(page, smtp):
    assert page.get("/api/email").json()["ready"] is False
    r = page.post("/api/email/test")
    assert r.status_code == 400 and "first" in r.json()["detail"]
    got = page.put("/api/email", json=ACCOUNT).json()
    assert got["ready"] and got["has_password"] and "password" not in got
    assert page.put("/api/email", json={**ACCOUNT, "to": "nobody"}).status_code == 400
    r = page.post("/api/email/test")
    assert r.status_code == 200 and r.json() == {"sent": "rob@example.com"}
    [msg] = smtp.sent
    assert msg["Subject"] == "Station Studio test email" and msg["To"] == "rob@example.com"
    assert "(Sent by Station Studio " in msg.get_content()
    smtp.fail = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    r = page.post("/api/email/test")
    assert r.status_code == 400 and "app password" in r.json()["detail"]


def test_a_scheduled_week_is_emailed_with_its_xml_and_a_summary(world, smtp):  # noqa: F811
    Session, scheduler, clock, tmp = world
    with Session() as db:
        week_email.save(db, week_email.clean(ACCOUNT, week_email.load(db)))
        sched.save(db, "ts", sched.Schedule(on=True, day=6, time="19:00", email=True), clock())
    clock.at = datetime(2026, 12, 6, 19, 0, 20).astimezone()
    [run] = scheduler.run_due()
    assert run["status"] == "ok" and run["emailed"] == "rob@example.com"
    [msg] = smtp.sent
    assert msg["Subject"] == "Test: week 1"
    body, xml = list(msg.iter_parts())
    text = body.get_content()
    assert "Week 1 of Test was made by itself, Sunday 6 December, 19:00." in text
    assert "3 songs: A 3." in text and f"Exported to {tmp / 'exports' / 'ts' / '001.xml'}." in text
    assert "The week's playlist is attached (001.xml)" in text
    assert xml.get_filename() == "001.xml" and xml.get_content_type() == "application/xml"
    assert xml.get_content() == (tmp / "exports" / "ts" / "001.xml").read_bytes()


def test_the_email_says_how_sending_went_and_what_went_wrong(world, smtp, monkeypatch):  # noqa: F811
    Session, scheduler, clock, tmp = world
    link(Session)
    with Session() as db:
        week_email.save(db, week_email.clean(ACCOUNT, week_email.load(db)))
        sched.save(db, "ts", sched.Schedule(on=True, send=True, email=True), clock())
    monkeypatch.setattr(stationserver, "send_week", lambda db, pid, body=None: {
        "station": "Studio A", "tracks": 1512, "missing_count": 3, "missing": []})
    scheduler.run("ts")
    text = list(smtp.sent[-1].iter_parts())[0].get_content()
    assert "Week 1 of Test was made." in text  # by hand: no "by itself"
    assert "Sent to Station Server (Studio A): 1,512 songs found, 3 not found on that computer." in text

    def refuse(db, pid, body=None):
        raise stationserver.LinkError("Station Server didn't answer")

    monkeypatch.setattr(stationserver, "send_week", refuse)
    run = scheduler.run("ts")
    text = list(smtp.sent[-1].iter_parts())[0].get_content()
    assert "What went wrong:\n- It wasn't sent to Station Server: Station Server didn't answer" in text
    assert run["status"] == "problem" and run["emailed"]


def test_a_week_that_cant_be_emailed_says_why(world, smtp):  # noqa: F811
    Session, scheduler, clock, tmp = world
    with Session() as db:
        sched.save(db, "ts", sched.Schedule(on=True, email=True), clock())
    run = scheduler.run("ts")  # no account yet
    assert run["status"] == "problem" and run["emailed"] is None
    assert run["problems"] == ["It wasn't emailed: set up email in Settings › Email first."]
    with Session() as db:
        week_email.save(db, week_email.clean(ACCOUNT, week_email.load(db)))
    smtp.fail = smtplib.SMTPAuthenticationError(535, b"no")
    run = scheduler.run("ts")
    assert run["problems"][0].startswith("It wasn't emailed: The mail server didn't accept the user name")
    assert run["week"] == 2  # the week's still made and exported


def test_an_export_that_failed_still_emails_the_week(world, smtp, monkeypatch):  # noqa: F811
    Session, scheduler, clock, tmp = world
    import api.scheduler as module

    def full(db, pid):
        raise OSError("No space left on device")

    monkeypatch.setattr(module, "export_playlist_to_disk", full)
    with Session() as db:
        week_email.save(db, week_email.clean(ACCOUNT, week_email.load(db)))
        sched.save(db, "ts", sched.Schedule(on=True, email=True), clock())
    run = scheduler.run("ts")
    assert run["emailed"] and list(smtp.sent[-1].iter_parts())[1].get_content().startswith(b"<?xml")
    assert "Exported to" not in list(smtp.sent[-1].iter_parts())[0].get_content()


def test_a_late_week_and_one_there_already_say_so(world):  # noqa: F811
    Session, *_ = world
    from engine.models import Station
    with Session() as db:
        station = db.query(Station).filter_by(slug="ts").one()
        late = {"week": 3, "playlist_id": None, "by": "schedule", "late": True, "due": "2026-12-06T19:00:00+00:00",
                "at": "2026-12-07T08:05:00+00:00", "made": True}
        subject, text = week_email.week_email(db, station, late)
        assert subject == "Test: week 3"
        assert "It was due Sunday 6 December, 19:00, when Studio wasn't running or the computer was asleep, so it " \
               "was made Monday 7 December, 08:05." in text
        _, text = week_email.week_email(db, station, {**late, "made": False, "late": False})
        assert text.startswith("Week 3 of Test was there already, so it wasn't made again.")
