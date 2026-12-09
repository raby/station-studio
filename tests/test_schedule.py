"""Scheduled weeks: the schedule itself (engine/schedule.py) — what a
schedule may be, when it comes round (on the computer's clock, through
the clocks changing), which of its times have been dealt with, and how
its runs are kept."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from engine import schedule as sched
from engine.database import make_engine, make_sessionmaker
from engine.models import Base


@pytest.fixture
def london(monkeypatch):
    """The computer's clock in London, where the clocks change."""
    monkeypatch.setenv("TZ", "Europe/London")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/schedule.db")
    Base.metadata.create_all(engine)
    with make_sessionmaker(engine)() as session:
        yield session
    engine.dispose()


def local(*args) -> datetime:
    return datetime(*args).astimezone()


SUNDAY_7PM = sched.Schedule(on=True, day=6, time="19:00")


def test_a_schedule_from_the_page():
    assert sched.clean({"on": True, "day": 0, "time": "07:30", "week": "after_on_air", "send": True,
                        "notify": 1}) == \
        sched.Schedule(on=True, day=0, time="07:30", week="after_on_air", send=True, email=False, notify=True)
    assert sched.clean({}) == sched.Schedule()  # off, Sunday at 19:00, the next week
    for bad, says in (({"day": 7}, r"Monday \(0\) to Sunday \(6\)"), ({"day": True}, "Monday"),
                      ({"time": "7pm"}, "hours and minutes"), ({"time": "24:00"}, "hours and minutes"),
                      ({"week": "last"}, "Which week")):
        with pytest.raises(ValueError, match=says):
            sched.clean(bad)
    assert SUNDAY_7PM.when_text() == "Sunday at 19:00"


def test_when_it_comes_round(london):
    # Wednesday 2 December 2026, noon: last Sunday 29 Nov, next Sunday 6 Dec.
    now = local(2026, 12, 2, 12, 0)
    assert sched.last_due(SUNDAY_7PM, now) == local(2026, 11, 29, 19, 0)
    assert sched.next_due(SUNDAY_7PM, now) == local(2026, 12, 6, 19, 0)
    # On the day: before the time it's last week's; at it, today's.
    assert sched.last_due(SUNDAY_7PM, local(2026, 12, 6, 18, 59)) == local(2026, 11, 29, 19, 0)
    assert sched.last_due(SUNDAY_7PM, local(2026, 12, 6, 19, 0)) == local(2026, 12, 6, 19, 0)
    assert sched.next_due(SUNDAY_7PM, local(2026, 12, 6, 19, 0)) == local(2026, 12, 13, 19, 0)


def test_the_clocks_changing_keeps_the_time_on_the_clock(london):
    # The clocks go back on Sunday 25 October 2026: still 19:00 on the clock.
    before = sched.last_due(SUNDAY_7PM, local(2026, 10, 20, 12, 0))
    after = sched.next_due(SUNDAY_7PM, local(2026, 10, 20, 12, 0))
    assert (before.hour, after.hour) == (19, 19)
    assert after - before == timedelta(days=7, hours=1)
    assert before.utcoffset() == timedelta(hours=1) and after.utcoffset() == timedelta(0)


def test_a_new_schedule_waits_for_its_next_time(db, london):
    now = local(2026, 12, 2, 12, 0)
    sched.save(db, "rebirth", SUNDAY_7PM, now)
    assert sched.handled(db, "rebirth") == local(2026, 11, 29, 19, 0)  # last Sunday: past already
    assert sched.due(db, now) == []
    assert sched.due(db, local(2026, 12, 6, 18, 59)) == []
    [due] = sched.due(db, local(2026, 12, 6, 19, 0, 30))
    assert (due.slug, due.at, due.missed) == ("rebirth", local(2026, 12, 6, 19, 0), 0)


def test_set_for_later_today_it_runs_today(db, london):
    sched.save(db, "rebirth", SUNDAY_7PM, local(2026, 12, 6, 18, 0))
    assert [d.at for d in sched.due(db, local(2026, 12, 6, 19, 1))] == [local(2026, 12, 6, 19, 0)]


def test_missed_times_are_caught_up_once(db, london):
    sched.save(db, "rebirth", SUNDAY_7PM, local(2026, 11, 2, 12, 0))
    # Studio not running for three Sundays: one run, for the latest.
    [due] = sched.due(db, local(2026, 11, 24, 9, 0))
    assert (due.at, due.missed) == (local(2026, 11, 22, 19, 0), 2)
    sched.record(db, "rebirth", {"status": "ok"}, due.at)
    assert sched.due(db, local(2026, 11, 24, 9, 1)) == []


def test_missed_times_are_counted_by_the_clock_as_the_clocks_change(db, london):
    # Dealt with Sunday 18 October (BST); Studio closed until after the
    # clocks went back on the 25th: just the one time missed, then 1 November's.
    sched.save(db, "rebirth", SUNDAY_7PM, local(2026, 10, 19, 12, 0))
    [due] = sched.due(db, local(2026, 11, 2, 9, 0))
    assert (due.at, due.missed) == (local(2026, 11, 1, 19, 0), 1)


def test_changing_only_what_it_sends_keeps_its_place(db, london):
    sched.save(db, "rebirth", SUNDAY_7PM, local(2026, 11, 2, 12, 0))
    # Sunday 8 Nov 19:00 has come and gone, Studio closed; then only "send" changes.
    sched.save(db, "rebirth", sched.Schedule(on=True, day=6, time="19:00", send=True), local(2026, 11, 9, 8, 0))
    assert [d.at for d in sched.due(db, local(2026, 11, 9, 8, 0))] == [local(2026, 11, 8, 19, 0)]
    # Moved to another time: what's past is dealt with.
    sched.save(db, "rebirth", sched.Schedule(on=True, day=0, time="07:00"), local(2026, 11, 9, 8, 0))
    assert sched.due(db, local(2026, 11, 9, 8, 0)) == []
    # Turned off and on again a week later: what went by while off doesn't run.
    sched.save(db, "rebirth", sched.Schedule(on=False, day=0, time="07:00"), local(2026, 11, 9, 8, 0))
    assert sched.due(db, local(2026, 11, 17, 8, 0)) == []
    sched.save(db, "rebirth", sched.Schedule(on=True, day=0, time="07:00"), local(2026, 11, 17, 8, 0))
    assert sched.due(db, local(2026, 11, 17, 8, 0)) == []


def test_a_schedule_with_nothing_dealt_with_starts_from_now(db, london):
    # Kept before (or edited by hand): its past times aren't run.
    sched._save(db, sched.SCHEDULES_KEY, {"rebirth": {"on": True, "day": 6, "time": "19:00"}})
    assert sched.due(db, local(2026, 12, 2, 12, 0)) == []
    assert sched.handled(db, "rebirth") == local(2026, 11, 29, 19, 0)


def test_unreadable_schedules_are_as_if_none(db):
    sched._save(db, sched.SCHEDULES_KEY, {"a": {"day": 9}, "b": "nonsense", "c": {"on": True}})
    assert sorted(sched.load_all(db)) == ["c"]
    assert sched.get(db, "a") == sched.Schedule()
    sched._save(db, sched.RUNS_KEY, {"c": {"handled": "not a time", "runs": "no"}})
    assert sched.handled(db, "c") is None and sched.runs(db, "c") == []


def test_runs_are_kept_newest_first_and_only_the_latest(db):
    for n in range(sched.KEEP_RUNS + 5):
        sched.record(db, "rebirth", {"n": n})
    got = sched.runs(db, "rebirth")
    assert len(got) == sched.KEEP_RUNS and got[0] == {"n": sched.KEEP_RUNS + 4}


def test_a_deleted_station_forgets_its_schedule(db, london):
    sched.save(db, "rebirth", SUNDAY_7PM, local(2026, 12, 2, 12, 0))
    sched.record(db, "rebirth", {"status": "ok"})
    sched.forget(db, "rebirth")
    assert sched.load_all(db) == {} and sched.runs(db, "rebirth") == [] and sched.handled(db, "rebirth") is None


def test_late_means_studio_wasnt_running_then():
    at = local(2026, 12, 6, 19, 0)
    assert not sched.late(at, at + timedelta(seconds=40))  # the next look
    assert sched.late(at, at + timedelta(hours=13))


def test_one_studio_on_a_database_runs_the_schedules(db):
    now = local(2026, 12, 2, 12, 0)
    assert sched.hold(db, "app", now)
    assert not sched.hold(db, "serve", now)  # the app has it
    assert sched.hold(db, "app", now + timedelta(seconds=30))  # and keeps it, saying so
    assert not sched.hold(db, "serve", now + timedelta(seconds=100))
    # The app stops saying so (it crashed): taken over once it lapses.
    assert sched.hold(db, "serve", now + timedelta(seconds=30) + sched.LEASE_FOR + timedelta(seconds=1))
    assert not sched.hold(db, "app", now + timedelta(seconds=200))


def test_letting_go_hands_it_over_straight_away(db):
    now = local(2026, 12, 2, 12, 0)
    sched.hold(db, "app", now)
    sched.let_go(db, "serve")  # not its to let go of
    assert not sched.hold(db, "serve", now)
    sched.let_go(db, "app")
    assert sched.hold(db, "serve", now)


def test_two_taking_it_at_once_cant_both_get_it(db, monkeypatch):
    now = local(2026, 12, 2, 12, 0)
    sched.hold(db, "app", now - timedelta(hours=1))  # long lapsed
    # The other Studio takes it between this one reading and writing.
    real_execute = db.execute
    from sqlalchemy import update

    def racing(statement, *args, **kwargs):
        if not isinstance(statement, type(update(sched.Config))):  # just as it writes
            return real_execute(statement, *args, **kwargs)
        monkeypatch.setattr(db, "execute", real_execute)  # once
        real_execute(update(sched.Config).where(sched.Config.key == sched.LEASE_KEY)
                     .values(value='{"by": "serve", "until": "x"}'))
        return real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", racing)
    assert not sched.hold(db, "app2", now)


def test_an_unreadable_hold_is_taken_over(db):
    sched._save(db, sched.LEASE_KEY, {"by": "app"})  # no until
    assert sched.hold(db, "serve", local(2026, 12, 2, 12, 0))
    row = db.query(sched.Config).filter_by(key=sched.LEASE_KEY).one()
    row.value = "nonsense"
    db.commit()
    sched.let_go(db, "serve")  # unreadable: left
    assert sched.hold(db, "serve", local(2026, 12, 2, 12, 0))


def test_which_days_a_scheduled_week_plays():
    """Where it's certain: Station Server holds a new week until its next
    week start (Monday 00:00 by default), but one made on a Monday arrives
    after that week has begun with nothing new to play, so it goes on
    straight away (weeks.py). Midweek, either can happen."""
    d = lambda *a: datetime(*a).date()  # noqa: E731
    assert sched.plays(local(2026, 12, 6, 19, 0)) == (d(2026, 12, 7), d(2026, 12, 13))  # a Sunday evening
    assert sched.plays(local(2026, 12, 7, 7, 30)) == (d(2026, 12, 7), d(2026, 12, 13))  # a Monday: straight away
    assert sched.plays(local(2026, 12, 13, 23, 59)) == (d(2026, 12, 14), d(2026, 12, 20))  # Sunday night
    assert sched.plays(local(2026, 12, 27, 19, 0)) == (d(2026, 12, 28), d(2027, 1, 3))  # into the new year
    for day in range(8, 13):  # Tuesday to Saturday: it depends on Server's recent weeks
        assert sched.plays(local(2026, 12, day, 12, 0)) is None
