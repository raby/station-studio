"""When a downloaded app can't start, say why on screen, not only in its
log file: the app has no terminal, and a log nobody knows about tells
nobody anything.

Often what fails is a helper the opened app started (the Mac apps run in
one, and Station Player does on Windows too). The helper writes why with
note() as it stops; the opened app, done waiting for it (wait_for_helper
notices at once when it has stopped), shows that with tell(), or why_not()
when the helper stopped without a word. fail() notes or tells, as fits.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

FILE = "start-failed.txt"
# An older note is from some other start, not the one being waited for.
FRESH = 600


def note(folder: Path, reason: str) -> None:
    """Leave `reason` for the app waiting on this one (a helper's last
    word), making the folder on a first start that stops before anything
    else has. Best effort: a note that can't be written leaves the log."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / FILE).write_text(reason, encoding="utf-8")
    except OSError as exc:
        logger.warning("Couldn't note why it stopped (%s): %s", exc, reason)


def clear(folder: Path) -> None:
    """Before starting a helper: no note from an earlier start is left to
    be mistaken for this one's."""
    try:
        (folder / FILE).unlink(missing_ok=True)
    except OSError:
        pass


def take(folder: Path, now: float | None = None) -> str | None:
    """The note a helper left, read once (then removed), or None when
    there's none from the last ten minutes."""
    path = folder / FILE
    try:
        written = path.stat().st_mtime
        text = path.read_text(encoding="utf-8").strip()
        path.unlink()
    except OSError:
        return None
    now = time.time() if now is None else now
    return text if text and now - written < FRESH else None


def wait_for_helper(answering: Callable[[], bool], helper: subprocess.Popen | None, seconds: float,
                    step: float = 0.2, clock=time.monotonic, sleep=time.sleep) -> bool:
    """Wait for the app to answer, as a helper starts it: True once it
    does. False when time runs out, or as soon as the helper has stopped
    without it answering (no point waiting out the minute then)."""
    deadline = clock() + seconds
    while clock() < deadline:
        if answering():
            return True
        if helper is not None and helper.poll() is not None:
            # Stopped: perhaps because another copy answers already.
            return bool(answering())
        sleep(step)
    return False


def why_not(folder: Path, helper: subprocess.Popen | None, waited: str) -> str:
    """Why the helper's app didn't answer, once wait_for_helper() gave up:
    the note it left, else that it stopped (and how), else that it didn't
    answer in time (`waited`, such as "a minute") and may yet."""
    noted = take(folder)
    if noted:
        return noted
    code = helper.poll() if helper is not None else None
    if code is not None:
        return f"It stopped as it started (exit code {code}), before it could say why."
    return (f"It didn't answer within {waited} of starting. It may still be starting (the first start "
            "after a download can be slow): if it doesn't open soon, open it again.")


def unexpected(exc: BaseException) -> str:
    """The reason to give for an error nobody expected as it started."""
    return f"Something went wrong as it started: {str(exc) or type(exc).__name__}"


def tell(name: str, reason: str, log: Path | None = None, show: Callable[[str, str], None] | None = None,
         frozen: bool | None = None) -> None:
    """Say why `name` couldn't start: in a dialog in the downloaded app,
    on stderr otherwise (a terminal shows it). Logged too. Never raises."""
    logger.error("%s couldn't start: %s", name, reason)
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    title = f"{name} couldn't start"
    detail = f"{reason}\n\nMore in its log: {log}" if log else reason
    if show is None and not frozen:
        print(f"{title}: {reason}", file=sys.stderr)
        return
    try:
        (show or _dialog)(title, detail)
    except Exception:  # never let the telling be what fails
        logger.exception("Couldn't show why %s couldn't start", name)


def fail(folder: Path, name: str, reason: str, log: Path | None = None, helper: bool = False, **kw) -> int:
    """It can't start: a helper notes why, for the app that opened it to
    tell; anything else tells now. Returns 1, the exit code to stop with."""
    if helper:
        logger.error("%s couldn't start: %s", name, reason)
        note(folder, reason)
    else:
        tell(name, reason, log, **kw)
    return 1


def _dialog(title: str, detail: str) -> None:  # pragma: no cover - needs a Mac or Windows
    if sys.platform == "darwin":
        import AppKit

        application = AppKit.NSApplication.sharedApplication()
        application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
        application.activateIgnoringOtherApps_(True)
        alert = AppKit.NSAlert.alloc().init()
        alert.setAlertStyle_(AppKit.NSAlertStyleCritical)
        alert.setMessageText_(title)
        alert.setInformativeText_(detail)
        alert.addButtonWithTitle_("OK")
        alert.runModal()
    elif sys.platform == "win32":
        import ctypes

        # MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(None, detail, title, 0x0 | 0x10 | 0x10000 | 0x40000)
    else:
        print(f"{title}: {detail}", file=sys.stderr)
