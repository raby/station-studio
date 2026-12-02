"""Settings › Phone: the ntfy topic scheduled weeks tell the phone
through (engine/week_notify.py).

- GET  /api/phone       — the topic's link ("" when there isn't one)
- PUT  /api/phone       — change it ("" turns it off)
- POST /api/phone/test  — send a test notification (400 says what went wrong)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from station_appkit import ntfy

from api.deps import get_db
from engine import week_notify

router = APIRouter(tags=["phone"])


class PhoneIn(BaseModel):
    ntfy: str = ""


@router.get("/api/phone")
def get_phone(db: Session = Depends(get_db)) -> dict:
    return {"ntfy": week_notify.load(db)}


@router.put("/api/phone")
def put_phone(payload: PhoneIn, db: Session = Depends(get_db)) -> dict:
    try:
        topic = week_notify.clean(payload.ntfy)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    week_notify.save(db, topic)
    return {"ntfy": topic}


@router.post("/api/phone/test")
def test_phone(db: Session = Depends(get_db)) -> dict:
    topic = week_notify.load(db)
    if not topic:
        raise HTTPException(400, "Enter your ntfy topic's link first")
    try:
        week_notify.send(topic, "Station Studio test",
                         "This is a test from Station Studio's Settings › Phone: scheduled weeks "
                         "tell your phone how they went from here.", tags=["radio"])
    except Exception as exc:  # the notification server's, or the network's, in words
        raise HTTPException(400, ntfy.explain(exc, topic))
    return {"sent": topic}
