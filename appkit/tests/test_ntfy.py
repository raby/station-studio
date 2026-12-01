import json
import socket
import urllib.error
from email.message import Message

import pytest

from station_appkit import ntfy


class _Resp:
    def __init__(self):
        self.read_called = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        self.read_called = True
        return b"{}"


def test_check_takes_a_topic_link():
    assert ntfy.check("  https://ntfy.sh/rebirth-k7m2q ") == "https://ntfy.sh/rebirth-k7m2q"
    assert ntfy.check("http://ntfy.example.com:8080/my_topic") == "http://ntfy.example.com:8080/my_topic"


@pytest.mark.parametrize("bad", ["", "ntfy.sh/topic", "https://ntfy.sh/", "https://ntfy.sh/a/b",
                                 "https://ntfy.sh/has space", "ftp://ntfy.sh/topic", "https://ntfy.sh/" + "x" * 65])
def test_check_says_what_a_topic_looks_like(bad):
    with pytest.raises(ValueError, match="https://ntfy.sh/your-topic-name"):
        ntfy.check(bad)


def test_send_posts_json_to_the_servers_root():
    seen = {}
    resp = _Resp()

    def opener(req, timeout):
        seen["req"], seen["timeout"] = req, timeout
        return resp

    ntfy.send("https://ntfy.example.com/rebirth", "Rebirth:\n week 13", "Made.\nExported.", priority=4,
              tags=["warning"], agent="station-studio/9", opener=opener, timeout=5)
    req = seen["req"]
    assert req.full_url == "https://ntfy.example.com/"
    assert req.get_method() == "POST"
    assert req.get_header("Content-type") == "application/json"
    assert req.get_header("User-agent") == "station-studio/9"
    assert json.loads(req.data) == {"topic": "rebirth", "title": "Rebirth: week 13", "message": "Made.\nExported.",
                                    "priority": 4, "tags": ["warning"]}
    assert seen["timeout"] == 5 and resp.read_called


def _http(code, reason):
    return urllib.error.HTTPError("https://ntfy.sh/", code, reason, Message(), None)


@pytest.mark.parametrize("exc, words", [
    (_http(429, "Too Many Requests"), "ntfy.sh says too many notifications were sent"),
    (_http(403, "Forbidden"), "ntfy.sh wouldn't take it: that topic needs a login."),
    (_http(500, "Internal Server Error"), "ntfy.sh wouldn't take it (500 Internal Server Error)."),
    (urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), "There's no server called ntfy.sh"),
    (urllib.error.URLError(TimeoutError("timed out")), "ntfy.sh didn't answer"),
    (TimeoutError("timed out"), "ntfy.sh didn't answer"),
    (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), "ntfy.sh refused the connection"),
    (urllib.error.URLError(OSError(101, "Network is unreachable")), "Couldn't reach ntfy.sh: Network is unreachable"),
    (urllib.error.URLError("something odd"), "something odd"),
])
def test_explain_says_what_went_wrong(exc, words):
    assert words in ntfy.explain(exc, "https://ntfy.sh/rebirth")


def test_explain_without_a_topic():
    assert ntfy.explain(_http(500, "Oops")) == "The notification server wouldn't take it (500 Oops)."
