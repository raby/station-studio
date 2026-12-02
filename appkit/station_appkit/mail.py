"""Sending an email through the person's own email account.

Station Server's alerts and Station Studio's scheduled weeks both send
email this way: through the outgoing (SMTP) server of an account the
person already has, with its user name and password (for Gmail or
iCloud, an app password), so there's no service of ours in between.
One copy of it, here, for both.

    server = MailServer(host="smtp.gmail.com", port=587, security="starttls",
                        user="me@gmail.com", password="app password")
    send(server, to="me@gmail.com", subject="…", body="…",
         attachments=[Attachment("013.xml", data, "application/xml")])

`check` says what's wrong with the details before they're kept, and
`explain` turns what went wrong sending into words for the page.
"""
from __future__ import annotations

import re
import smtplib
import socket
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

SECURITY = ("starttls", "ssl", "none")
TIMEOUT = 20
_ADDRESS = re.compile(r"^[^@\s,<>]+@[^@\s,<>]+$")  # as Station Server has always taken them


@dataclass(frozen=True)
class MailServer:
    host: str
    port: int = 587
    security: str = "starttls"  # starttls (587), ssl (465), or none
    user: str = ""
    password: str = ""


@dataclass(frozen=True)
class Attachment:
    filename: str
    data: bytes
    mime: str = "application/octet-stream"  # "application/xml", say


def is_address(text: str) -> bool:
    return bool(_ADDRESS.match(text or ""))


def check(host: str, port, security: str, to: str, sender: str = "") -> int:
    """Raise ValueError saying what's wrong with these details; returns
    the port as a number."""
    if not to:
        raise ValueError("Enter the address to send to")
    for addr in (to, sender):
        if addr and not is_address(addr):
            raise ValueError(f"{addr} isn't an email address")
    if not host:
        raise ValueError("To send emails, enter the mail server too")
    if security not in SECURITY:
        raise ValueError("The mail server's security is STARTTLS, SSL or none")
    try:
        number = int(port)
    except (TypeError, ValueError):
        raise ValueError("The mail server's port is a number like 587") from None
    if not 1 <= number <= 65535:
        raise ValueError("The mail server's port is a number like 587")
    return number


def _sendable(text: str) -> str:
    """`text`, with any character UTF-8 can't hold (half of a surrogate
    pair, as a file name's odd byte can turn up in an error or a path)
    as ?, which would otherwise stop the email going at all."""
    return text.encode("utf-8", "replace").decode("utf-8")


def send(server: MailServer, *, to: str, subject: str, body: str, sender: str = "",
         attachments: tuple[Attachment, ...] | list[Attachment] = (), smtp=None,
         timeout: float = TIMEOUT) -> None:
    """Send one email. Raises what smtplib or the network raised (see
    explain). `smtp` stands in for the connection in tests."""
    msg = EmailMessage()
    msg["Subject"] = " ".join(_sendable(subject).split())  # one line: a header can't hold a line break
    # From: as given, or the account's user name when it's an address
    # (as it usually is), or else the address it goes to.
    msg["From"] = sender or (server.user if is_address(server.user) else to)
    msg["To"] = to
    msg.set_content(_sendable(body))
    for a in attachments:
        main, _, sub = a.mime.partition("/")
        msg.add_attachment(a.data, maintype=main or "application", subtype=sub or "octet-stream",
                           filename=a.filename)
    if smtp is None:
        if server.security == "ssl":
            smtp = smtplib.SMTP_SSL(server.host, server.port, timeout=timeout,
                                    context=ssl.create_default_context())
        else:
            smtp = smtplib.SMTP(server.host, server.port, timeout=timeout)
    with smtp:
        if server.security == "starttls":
            smtp.starttls(context=ssl.create_default_context())
        if server.user:
            smtp.login(server.user, server.password)
        smtp.send_message(msg)


def explain(exc: BaseException, server: MailServer | None = None) -> str:
    """What went wrong sending, in words for the page."""
    where = f"{server.host}:{server.port}" if server else "the mail server"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return ("The mail server didn't accept the user name and password. For Gmail or iCloud, "
                "make an app password in your account's security settings and use that.")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server wouldn't send to that address."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "The mail server wouldn't send from that address: try leaving From empty."
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return f"{where} doesn't offer that security: try STARTTLS on port 587, or SSL on 465."
    if isinstance(exc, ssl.SSLCertVerificationError):
        said = getattr(exc, "verify_message", None) or getattr(exc, "reason", None) or exc
        return (f"{where}'s certificate couldn't be checked ({said}): check the "
                "mail server's name is the one your provider gives.")
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return (f"{where} closed the connection: check the security goes with the port (STARTTLS with "
                "587, SSL with 465).")
    if isinstance(exc, ssl.SSLError):
        return (f"Couldn't make a secure connection to {where}: STARTTLS goes with port 587, "
                "SSL with 465.")
    if isinstance(exc, socket.gaierror):
        return f"There's no mail server called {server.host if server else 'that'}: check its name."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return f"{where} didn't answer: check its name and port, and that this computer is online."
    if isinstance(exc, ConnectionRefusedError):
        return f"{where} refused the connection: check its port."
    if isinstance(exc, smtplib.SMTPException):
        text = str(exc).strip()
        return f"The mail server said: {text}" if text else "The mail server wouldn't send it."
    if isinstance(exc, OSError):
        return f"Couldn't reach {where}: {exc.strerror or exc}"
    return str(exc) or type(exc).__name__
