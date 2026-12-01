"""Emailing scheduled weeks: Settings › Email, and each week's email.

Settings › Email keeps the person's own email account (its outgoing
server, user name and password; for Gmail or iCloud an app password),
once, in the Config table, as Station Server keeps its alerts' account.
A station's schedule with Email it on (engine/schedule.py) then emails
each week it makes (api/scheduler.py): the week's iTunes XML attached,
and a short summary (its songs by source, where it was exported, what
Station Server said, anything that went wrong). Sent through
station_appkit.mail, the same code Station Server's alerts send with.

The password is kept with the rest of Studio's settings, as Station
Server keeps its own, and never goes back to the page.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy.orm import Session
from station_appkit import mail

from engine.models import Config, Playlist, Station

CONFIG_KEY = "email"


@dataclass(frozen=True)
class EmailSettings:
    to: str = ""
    sender: str = ""  # From; empty: the user name
    host: str = ""
    port: int = 587
    security: str = "starttls"
    user: str = ""
    password: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.to and self.host)

    def server(self) -> mail.MailServer:
        return mail.MailServer(host=self.host, port=self.port, security=self.security,
                               user=self.user, password=self.password)

    def for_page(self) -> dict:
        data = asdict(self)
        data.pop("password")
        data["has_password"] = bool(self.password)
        data["ready"] = self.ready
        return data


def load(db: Session) -> EmailSettings:
    row = db.query(Config).filter(Config.key == CONFIG_KEY).first()
    try:
        raw = json.loads(row.value) if row and row.value else {}
        return EmailSettings(**{k: v for k, v in raw.items() if k in EmailSettings.__dataclass_fields__})
    except (ValueError, TypeError):
        return EmailSettings()


def clean(raw: dict, existing: EmailSettings) -> EmailSettings:
    """From the page; raises ValueError saying what's wrong. A blank
    password keeps the one kept (the page never sees it); all blank
    turns email off."""
    text = {k: str(raw.get(k) or "").strip() for k in ("to", "sender", "host", "security", "user")}
    password = raw.get("password")
    password = existing.password if password in (None, "") else str(password)
    if not text["to"] and not text["host"]:
        return EmailSettings(security=text["security"] or "starttls")  # off
    security = text["security"] or "starttls"
    port = mail.check(text["host"], raw.get("port", 587), security, text["to"], text["sender"])
    return EmailSettings(to=text["to"], sender=text["sender"], host=text["host"], port=port,
                         security=security, user=text["user"], password=password if text["user"] else "")


def save(db: Session, settings: EmailSettings) -> None:
    row = db.query(Config).filter(Config.key == CONFIG_KEY).first()
    value = json.dumps(asdict(settings))
    if row:
        row.value = value
    else:
        db.add(Config(key=CONFIG_KEY, value=value))
    db.commit()


def send(settings: EmailSettings, subject: str, body: str, attachments=(), smtp=None) -> None:
    from station_studio import __version__

    mail.send(settings.server(), to=settings.to, sender=settings.sender, subject=subject,
              body=f"{body}\n\n(Sent by Station Studio {__version__}.)\n", attachments=attachments, smtp=smtp)


def _when(iso: str | None) -> str:
    try:
        at = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        at = None
    return f"{at:%A} {at.day} {at:%B}, {at:%H:%M}" if at else ""  # (no %-d: Windows hasn't it)


def week_email(db: Session, station: Station, run: dict) -> tuple[str, str]:
    """The subject and summary of the email for a run's week."""
    playlist = db.query(Playlist).filter(Playlist.id == run["playlist_id"]).first()
    week = run["week"]
    subject = f"{station.name}: week {week}"
    lines = []
    made = (f"Week {week} of {station.name} was made" + (" by itself" if run.get("by") == "schedule" else "")
            + (f", {_when(run.get('due'))}" if run.get("due") else "") + ".")
    if run.get("made") is False:
        made = f"Week {week} of {station.name} was there already, so it wasn't made again."
    lines.append(made)
    if run.get("late"):
        lines.append(f"It was due {_when(run.get('due'))}, when Studio wasn't running or the computer was asleep, "
                     f"so it was made {_when(run.get('at'))}.")
    if playlist is not None:
        by_source = Counter(e.source_name or "Other" for e in playlist.entries)
        total = sum(by_source.values())
        parts = ", ".join(f"{name} {n:,}" for name, n in by_source.most_common())
        lines.append(f"{total:,} songs: {parts}." if parts else f"{total:,} songs.")
    if run.get("exported"):
        lines.append(f"Exported to {run['exported']}.")
    sent = run.get("sent")
    if isinstance(sent, dict):
        found = sent.get("tracks")
        missing = sent.get("missing_count") or 0
        said = f"{found:,} songs found" if isinstance(found, int) else "sent"
        if missing:
            said += f", {missing:,} not found on that computer"
        lines.append(f"Sent to Station Server{' (' + sent['station'] + ')' if sent.get('station') else ''}: {said}.")
    if run.get("problems"):
        lines.append("")
        lines.append("What went wrong:")
        lines.extend(f"- {p}" for p in run["problems"])
    lines.append("")
    lines.append(f"The week's playlist is attached ({week:03d}.xml): import it into Music or iTunes, "
                 "or put it where Station Player or Station Server reads its weeks.")
    return subject, "\n".join(lines)
