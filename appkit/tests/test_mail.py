"""Sending email through the person's own account (station_appkit/mail.py),
as Station Server's alerts and Station Studio's scheduled weeks do: what's
checked, what goes to the mail server, and what's said when it fails."""
import smtplib
import socket
import ssl

import pytest

from station_appkit import mail


class Smtp:
    def __init__(self, fail=None):
        self.calls = []
        self.sent = []
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.calls.append("quit")
        return False

    def starttls(self, context):
        self.calls.append("starttls")

    def login(self, user, password):
        if self.fail:
            raise self.fail
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append("send")
        self.sent.append(msg)


SERVER = mail.MailServer(host="smtp.gmail.com", port=587, security="starttls", user="me@gmail.com",
                         password="app-pass")


def test_an_email_with_an_attachment():
    smtp = Smtp()
    mail.send(SERVER, to="rob@example.com", subject="Rebirth: week 13", body="1,512 songs.",
              attachments=[mail.Attachment("013.xml", b"<?xml version='1.0'?><plist/>", "application/xml")],
              smtp=smtp)
    assert smtp.calls == ["starttls", ("login", "me@gmail.com", "app-pass"), "send", "quit"]
    [msg] = smtp.sent
    assert (msg["To"], msg["From"], msg["Subject"]) == ("rob@example.com", "me@gmail.com", "Rebirth: week 13")
    body, attached = list(msg.iter_parts())
    assert body.get_content().strip() == "1,512 songs."
    assert attached.get_filename() == "013.xml" and attached.get_content_type() == "application/xml"
    assert attached.get_content() == b"<?xml version='1.0'?><plist/>"


def test_from_falls_back_to_the_user_then_the_address():
    smtp = Smtp()
    mail.send(SERVER, to="rob@example.com", sender="station@example.com", subject="s", body="b", smtp=smtp)
    mail.send(mail.MailServer(host="mail.local", security="none"), to="rob@example.com", subject="s", body="b",
              smtp=smtp)
    mail.send(mail.MailServer(host="mail.local", security="none", user="rob"), to="rob@example.com", subject="s",
              body="b", smtp=smtp)
    # A user name that isn't an address isn't a From either.
    assert [m["From"] for m in smtp.sent] == ["station@example.com", "rob@example.com", "rob@example.com"]
    assert "starttls" not in smtp.calls[4:] and all(c != ("login", "", "") for c in smtp.calls)


def test_ssl_and_none_connect_their_own_way(monkeypatch):
    made = []

    def maker(kind):
        def make(host, port, timeout, context=None):
            made.append((kind, host, port, timeout, context is not None))
            return Smtp()
        return make

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", maker("ssl"))
    monkeypatch.setattr(mail.smtplib, "SMTP", maker("plain"))
    mail.send(mail.MailServer(host="smtp.mail.me.com", port=465, security="ssl"), to="a@b.c", subject="s", body="b")
    mail.send(mail.MailServer(host="mail.local", port=25, security="none"), to="a@b.c", subject="s", body="b",
              timeout=5)
    assert made == [("ssl", "smtp.mail.me.com", 465, 20, True), ("plain", "mail.local", 25, 5, False)]


def test_the_details_are_checked():
    assert mail.check("smtp.gmail.com", "587", "starttls", "rob@example.com") == 587
    for args, says in ((("smtp.x", 587, "starttls", ""), "address to send to"),
                       (("smtp.x", 587, "starttls", "rob"), "rob isn't an email address"),
                       (("smtp.x", 587, "starttls", "a@b.c", "me at home"), "me at home isn't"),
                       (("", 587, "starttls", "a@b.c"), "enter the mail server"),
                       (("smtp.x", 587, "tls", "a@b.c"), "STARTTLS, SSL or none"),
                       (("smtp.x", "five", "starttls", "a@b.c"), "a number like 587"),
                       (("smtp.x", 70000, "starttls", "a@b.c"), "a number like 587")):
        with pytest.raises(ValueError, match=says):
            mail.check(*args)
    assert mail.is_address("rob@localhost")  # as Station Server has always taken them


@pytest.mark.parametrize("exc, says", [
    (smtplib.SMTPAuthenticationError(535, b"bad"), "didn't accept the user name and password"),
    (smtplib.SMTPRecipientsRefused({"x@y": (550, b"no")}), "wouldn't send to that address"),
    (smtplib.SMTPSenderRefused(553, b"no", "x@y"), "wouldn't send from that address"),
    (smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server."),
     "smtp.gmail.com:587 doesn't offer that security"),
    (ssl.SSLError("wrong version number"), "Couldn't make a secure connection to smtp.gmail.com:587"),
    (ssl.SSLCertVerificationError(1, "certificate verify failed: Hostname mismatch"),
     "smtp.gmail.com:587's certificate couldn't be checked"),
    (smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
     "closed the connection: check the security goes with the port"),
    (socket.gaierror(8, "nodename nor servname provided"), "There's no mail server called smtp.gmail.com"),
    (TimeoutError("timed out"), "smtp.gmail.com:587 didn't answer"),
    (ConnectionRefusedError(61, "Connection refused"), "refused the connection"),
    (smtplib.SMTPDataError(554, b"Message rejected"), "The mail server said:"),
    (OSError(65, "No route to host"), "Couldn't reach smtp.gmail.com:587: No route to host"),
    (ValueError("odd"), "odd"),
])
def test_what_went_wrong_in_words(exc, says):
    assert says in mail.explain(exc, SERVER)


def test_the_subject_is_one_line():
    smtp = Smtp()
    mail.send(SERVER, to="a@b.c", subject="Rebirth\nRadio:\r\n week 13", body="b", smtp=smtp)
    assert smtp.sent[0]["Subject"] == "Rebirth Radio: week 13"


def test_odd_characters_dont_stop_it_going():
    # A file name's odd byte, decoded as half a surrogate pair, turning up
    # in the summary (an export path, a problem): UTF-8 can't hold it.
    smtp = Smtp()
    mail.send(SERVER, to="a@b.c", subject="Week 13 \udcff", body="Exported to /x/\udcff.xml", smtp=smtp)
    msg = smtp.sent[0]
    assert msg["Subject"] == "Week 13 ?"
    assert msg.get_content().strip() == "Exported to /x/?.xml"
    msg.as_bytes()  # and it can be sent as bytes


def test_a_failure_while_sending_is_raised_for_explain():
    with pytest.raises(smtplib.SMTPAuthenticationError):
        mail.send(SERVER, to="a@b.c", subject="s", body="b", smtp=Smtp(fail=smtplib.SMTPAuthenticationError(535, b"")))
    assert "the mail server" in mail.explain(TimeoutError(), None)
