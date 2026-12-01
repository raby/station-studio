"""Telling the person's phone how each scheduled week went: Settings › Phone.

Through ntfy (https://ntfy.sh), as Station Server's alerts are: the
person installs the free ntfy app, subscribes to a topic of their own
(a long name nobody would guess: anyone who knows it can read it), and
puts the topic's link here, once (the Config table). A station's
schedule with Tell my phone on (engine/schedule.py) then notifies after
each week it makes, or fails to (api/scheduler.py): the week, what was
done with it, and anything that went wrong. Sent through
station_appkit.ntfy, the same code Station Server's alerts send with,
so one topic can take both.

    phone:  {"ntfy": "https://ntfy.sh/<topic>"}
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session
from station_appkit import ntfy

from engine.models import Config, Station

CONFIG_KEY = "phone"
# ntfy takes 4,096 bytes of message: a run's problems fit well within it.
MESSAGE_MAX = 3000


def load(db: Session) -> str:
    """The topic's link; "" when it isn't set."""
    row = db.query(Config).filter(Config.key == CONFIG_KEY).first()
    try:
        raw = json.loads(row.value) if row and row.value else {}
        topic = raw.get("ntfy") if isinstance(raw, dict) else ""
        return topic if isinstance(topic, str) else ""
    except ValueError:
        return ""


def clean(topic: str | None) -> str:
    """From the page; "" turns it off. Raises ValueError saying what's wrong."""
    topic = (topic or "").strip()
    return ntfy.check(topic) if topic else ""


def save(db: Session, topic: str) -> None:
    row = db.query(Config).filter(Config.key == CONFIG_KEY).first()
    value = json.dumps({"ntfy": topic})
    if row:
        row.value = value
    else:
        db.add(Config(key=CONFIG_KEY, value=value))
    db.commit()


def send(topic: str, title: str, message: str, *, priority: int = 3, tags=()) -> None:
    from station_studio import __version__

    ntfy.send(topic, title, message, priority=priority, tags=tags, agent=f"station-studio/{__version__}")


def week_notification(station: Station, run: dict) -> tuple[str, str, int, list[str]]:
    """The title, message, priority and tags (ntfy's emoji) for a run:
    a quiet one when it went well, a louder one when it didn't."""
    week = run.get("week")
    failed = run.get("status") == "failed"
    if not week:
        title = f"{station.name}: the week wasn't made"
    elif failed and not run.get("playlist_id"):
        title = f"{station.name}: week {week} wasn't made"
    else:  # (made, or there already, and maybe something after went wrong: the message says)
        title = f"{station.name}: week {week}"
    lines = []
    if failed:
        lines.append(run.get("message") or "Something went wrong.")
    else:
        done = ["was there already" if run.get("made") is False else "made"]
        if run.get("exported"):
            done.append("exported")
        sent = run.get("sent")
        if isinstance(sent, dict):
            missing = sent.get("missing_count") or 0
            done.append("sent to Station Server" + (f" ({missing:,} songs not found there)" if missing else ""))
        if run.get("emailed"):
            done.append(f"emailed to {run['emailed']}")
        said = ", ".join(done[:-1]) + " and " + done[-1] if len(done) > 1 else done[0]
        lines.append(f"Week {week} {said}.")
    if run.get("late"):
        lines.append("It ran late: Studio wasn't running at its time, or the computer was asleep.")
    problems = run.get("problems") or []
    if problems:
        lines.append("")
        lines.extend(f"• {p}" for p in problems)
    message = "\n".join(lines)
    if len(message) > MESSAGE_MAX:
        message = message[:MESSAGE_MAX - 1].rstrip() + "…"
    if failed:
        return title, message, 4, ["x"]
    if problems:
        return title, message, 4, ["warning"]
    return title, message, 3, ["white_check_mark"]
