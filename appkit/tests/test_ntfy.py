import io
import json
import socket
import ssl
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


def test_a_long_message_is_cut_in_bytes():
    assert ntfy.fit("short") == "short"
    assert ntfy.fit("é" * 2000) == "é" * 2000  # 4,000 bytes: just fits
    cut = ntfy.fit("é" * 3000)  # 6,000 bytes, though only 3,000 characters
    assert cut.endswith("…") and len(cut.encode("utf-8")) <= ntfy.MESSAGE_BYTES
    assert ntfy.fit("a€€", limit=6) == "a…"  # 7 bytes; never half a character
    assert ntfy.fit("Can't write /x/\udcff.xml") == "Can't write /x/?.xml"  # a file name's odd byte

    seen = {}

    def opener(req, timeout):
        seen["body"] = json.loads(req.data)
        return _Resp()

    ntfy.send("https://ntfy.sh/t", "T", "x" * 9000, opener=opener)
    assert len(seen["body"]["message"].encode("utf-8")) <= ntfy.MESSAGE_BYTES


def _http(code, reason):
    # with a body, so it can be closed (an unclosed one warns, on Python 3.14)
    return urllib.error.HTTPError("https://ntfy.sh/", code, reason, Message(), io.BytesIO(b""))


def _cert():
    err = ssl.SSLCertVerificationError(1, "certificate verify failed")
    err.verify_message = "self-signed certificate"
    return urllib.error.URLError(err)


@pytest.mark.parametrize("make, words", [
    (lambda: _http(429, "Too Many Requests"),
     "ntfy.sh is turning notifications away, as too many were sent: try again later."),
    (lambda: _http(403, "Forbidden"), "ntfy.sh wouldn't take it: that topic needs a login."),
    (lambda: _http(500, "Internal Server Error"), "ntfy.sh wouldn't take it (500 Internal Server Error)."),
    (lambda: urllib.error.URLError(socket.gaierror(-2, "Name or service not known")),
     "There's no server called ntfy.sh: check the topic's link, and that this computer is online."),
    (_cert, "ntfy.sh's security certificate couldn't be checked (self-signed certificate)."),
    (lambda: urllib.error.URLError(TimeoutError("timed out")), "ntfy.sh didn't answer"),
    (lambda: TimeoutError("timed out"), "ntfy.sh didn't answer"),
    (lambda: urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
     "ntfy.sh refused the connection"),
    (lambda: urllib.error.URLError(OSError(101, "Network is unreachable")),
     "Couldn't reach ntfy.sh: Network is unreachable"),
    (lambda: urllib.error.URLError("something odd"), "something odd"),
])
def test_explain_says_what_went_wrong(make, words):
    exc = make()
    try:
        assert words in ntfy.explain(exc, "https://ntfy.sh/rebirth")
    finally:
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()


def test_explain_without_a_topic():
    exc = _http(500, "Oops")
    with exc:
        assert ntfy.explain(exc) == "The notification server wouldn't take it (500 Oops)."
    with _http(502, "") as exc:
        assert ntfy.explain(exc, "https://ntfy.sh/t") == "ntfy.sh wouldn't take it (502)."
    assert ntfy.explain(urllib.error.URLError(TimeoutError())) == "The notification server didn't answer: " \
        "check that this computer is online."
