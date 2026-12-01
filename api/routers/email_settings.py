"""Settings › Email: the account scheduled weeks are emailed through
(engine/week_email.py).

- GET  /api/email       — the account, without its password
- PUT  /api/email       — change it (a blank password keeps the one kept; all blank turns email off)
- POST /api/email/test  — send a test email (400 says what went wrong)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from station_appkit import mail

from api.deps import get_db
from engine import week_email

router = APIRouter(tags=["email"])


class EmailIn(BaseModel):
    to: str = ""
    sender: str = ""
    host: str = ""
    port: int | str = 587
    security: str = "starttls"
    user: str = ""
    password: str | None = None


@router.get("/api/email")
def get_email(db: Session = Depends(get_db)) -> dict:
    return week_email.load(db).for_page()


@router.put("/api/email")
def put_email(payload: EmailIn, db: Session = Depends(get_db)) -> dict:
    try:
        settings = week_email.clean(payload.model_dump(), week_email.load(db))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    week_email.save(db, settings)
    return settings.for_page()


@router.post("/api/email/test")
def test_email(db: Session = Depends(get_db)) -> dict:
    settings = week_email.load(db)
    if not settings.ready:
        raise HTTPException(400, "Enter the address to send to and the mail server first")
    try:
        week_email.send(settings, "Station Studio test email",
                        "This is a test from Station Studio's Settings › Email: weeks emailed by "
                        "Every week, by itself come from here.")
    except Exception as exc:  # the mail server's, or the network's, in words
        raise HTTPException(400, mail.explain(exc, settings.server()))
    return {"sent": settings.to}
