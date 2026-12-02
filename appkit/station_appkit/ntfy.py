"""A phone notification, through ntfy (https://ntfy.sh).

The person installs the free ntfy app and subscribes to a topic of their
own (a long, unguessable name: anyone who knows it can read it); then a
notification posted to that topic shows on their phone. Station Server's
alerts and Station Studio's scheduled weeks both notify this way: one
copy of it, here, for both. A topic on a server of their own works the
same (https://ntfy.example.com/topic).

    send("https://ntfy.sh/rebirth-k7m2q", "Rebirth: week 13", "Made and exported.",
         priority=3, tags=["white_check_mark"], agent="station-studio/1.30.0")
"""
from __future__ import annotations

import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

from station_appkit.updates import urlopen

TIMEOUT = 20
# ntfy takes 4,096 bytes of message (more is refused, or made an
# attachment): a longer one is cut, in bytes, as names may not be ASCII.
MESSAGE_BYTES = 4000
_TOPIC = re.compile(r"^https?://[^/\s]+/[\w-]{1,64}$")


def check(topic_url: str) -> str:
    """The topic's link, tidied; raises ValueError saying what's wrong."""
    url = (topic_url or "").strip()
    if not _TOPIC.match(url):
        raise ValueError("The phone notification topic is a link like https://ntfy.sh/your-topic-name")
    return url


def send(topic_url: str, title: str, message: str, *, priority: int = 3, tags=(), agent: str = "station-appkit",
         opener=None, timeout: float = TIMEOUT) -> None:
    """Post one notification (JSON, to the server's root, as ntfy takes
    it). Raises what urllib raised (see explain)."""
    opener = opener or urlopen
    parts = urllib.parse.urlsplit(topic_url)
    body = json.dumps({"topic": parts.path.strip("/"), "title": " ".join(title.split()), "message": fit(message),
                       "priority": priority, "tags": list(tags)}).encode("utf-8")
    req = urllib.request.Request(f"{parts.scheme}://{parts.netloc}/", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": agent})
    with opener(req, timeout=timeout) as resp:
        resp.read()


def fit(message: str, limit: int = MESSAGE_BYTES) -> str:
    """`message`, cut to `limit` bytes of UTF-8 (with …) if it's longer.
    A character UTF-8 can't hold (half of a pair, as a file name's odd
    byte can turn up in an error) becomes ?, rather than stop it going."""
    data = message.encode("utf-8", "replace")
    if len(data) <= limit:
        return data.decode("utf-8")
    return data[:limit - 3].decode("utf-8", "ignore").rstrip() + "…"  # … is 3 bytes


def explain(exc: BaseException, topic_url: str = "") -> str:
    """What went wrong notifying, in words for the page."""
    host = urllib.parse.urlsplit(topic_url).netloc
    where = host or "the notification server"  # in a sentence
    Where = host or "The notification server"  # starting one; a host stays as written (ntfy.sh)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 429:
            return f"{Where} is turning notifications away, as too many were sent: try again later."
        if exc.code in (401, 403):
            return f"{Where} wouldn't take it: that topic needs a login."
        return f"{Where} wouldn't take it ({' '.join(str(p) for p in (exc.code, exc.reason) if p)})."
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, socket.gaierror):
        return f"There's no server called {where}: check the topic's link, and that this computer is online."
    if isinstance(reason, ssl.SSLCertVerificationError):
        why = getattr(reason, "verify_message", None) or getattr(reason, "reason", None) or reason
        return f"{Where}'s security certificate couldn't be checked ({why})."
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return f"{Where} didn't answer: check that this computer is online."
    if isinstance(reason, ConnectionRefusedError):
        return f"{Where} refused the connection: check the topic's link."
    if isinstance(reason, OSError):
        return f"Couldn't reach {where}: {reason.strerror or reason}"
    return str(reason) or type(exc).__name__
