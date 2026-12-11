"""A station's scheduled weeks (engine/schedule.py, run by api/scheduler.py).

- GET  /api/stations/{slug}/schedule      — its schedule, when it next runs, its runs, the computer's clock
- PUT  /api/stations/{slug}/schedule      — change it
- POST /api/stations/{slug}/schedule/run  — run it now, in the background (202; 409 while it runs)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import get_db
from api.scheduler import Scheduler, get_scheduler, next_week_here
from engine import schedule as sched
from engine.models import Station

router = APIRouter(tags=["schedule"])


class ScheduleIn(BaseModel):
    on: bool = False
    day: int = 6
    time: str = "19:00"
    week: str = "next"
    send: bool = False
    email: bool = False
    notify: bool = False


def _station(db: Session, slug: str) -> Station:
    station = db.query(Station).filter(Station.slug == slug).first()
    if station is None:
        raise HTTPException(404, f"station '{slug}' not found")
    return station


def _view(db: Session, slug: str, scheduler: Scheduler) -> dict:
    now = scheduler.clock()
    schedule = sched.get(db, slug)
    nxt = None
    if schedule.on:
        at = sched.next_due(schedule, now)
        days = sched.plays(at)
        nxt = {"at": at.isoformat(timespec="minutes"),
               # Which week, as things stand now: none for the week after
               # Station Server's on air, known only when it's asked then.
               "week": next_week_here(db, _station(db, slug)) if schedule.week == "next" else None,
               # The days it plays, where that's certain (made on a Sunday or Monday).
               "plays": [d.isoformat() for d in days] if days else None}
    return {
        "schedule": {"on": schedule.on, "day": schedule.day, "time": schedule.time,
                     "week": schedule.week, "send": schedule.send, "email": schedule.email,
                     "notify": schedule.notify},
        "next_at": nxt["at"] if nxt else None,
        "next": nxt,
        "running": scheduler.running(slug),
        "runs": sched.runs(db, slug),
        # Times are this computer's: say which, as a page in another
        # place (or a server in Docker on UTC) would otherwise mislead.
        "clock": {"now": now.isoformat(timespec="minutes"), "zone": now.tzname() or ""},
    }


@router.get("/api/stations/{slug}/schedule")
def get_schedule(slug: str, db: Session = Depends(get_db),
                 scheduler: Scheduler = Depends(get_scheduler)) -> dict:
    _station(db, slug)
    return _view(db, slug, scheduler)


@router.put("/api/stations/{slug}/schedule")
def put_schedule(slug: str, payload: ScheduleIn, db: Session = Depends(get_db),
                 scheduler: Scheduler = Depends(get_scheduler)) -> dict:
    _station(db, slug)
    try:
        schedule = sched.clean(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    sched.save(db, slug, schedule, scheduler.clock())
    return _view(db, slug, scheduler)


@router.post("/api/stations/{slug}/schedule/run", status_code=202)
def run_schedule(slug: str, db: Session = Depends(get_db),
                 scheduler: Scheduler = Depends(get_scheduler)) -> dict:
    _station(db, slug)
    if not scheduler.run_now(slug):
        raise HTTPException(409, "It's running already")
    return _view(db, slug, scheduler)
