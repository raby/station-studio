"""Move to Applications, as many Mac apps offer.

Opened from its disk image, or from the Downloads folder, the downloaded
Mac app asks once it's opened whether to move itself into Applications
and open again from there. Left where it is, Update now and start at login
can't work: the disk image is gone after the next restart, and macOS runs
a download that hasn't been moved from a read-only copy of it somewhere
else (App Translocation).

The app's own program (the .app's window, not its helper) asks before it
starts the helper (`offer`). Later, the page's "Move to Applications"
(shown in place of Update now) and the app menu's item ask the window to
do it (StationAppWindow.moveToApplications_).

Moving copies the app into /Applications (or ~/Applications when the
person can't write to /Applications), replacing a copy already there
(which goes to the Trash), and puts the one in Downloads in the Trash. Once
the app has quit, a small script ejects the disk image and opens the moved
app. Nothing here touches the app's data folder.

The parts that decide and copy run anywhere (and are tested anywhere); the
dialog and the other-copies check need PyObjC, which only the Mac apps
carry, and import it when used.
"""
from __future__ import annotations

import logging
import os
import plistlib
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath

from station_appkit import App, updates

logger = logging.getLogger(__name__)

QUARANTINE = "com.apple.quarantine"
# How long another copy of the app may take to quit (it may ask first:
# Station Server with stations on air, say).
QUIT_WAIT = 60


class MoveError(Exception):
    """What went wrong, in words for the person moving the app."""


def translocated(bundle: Path) -> bool:
    return "/AppTranslocation/" in Path(bundle).as_posix()


def cannot_update_here(bundle: Path | str) -> bool:
    """Run from the disk image, or from macOS's read-only copy of a
    download: Update now and start at login refuse (selfupdate.mac_app,
    login.Login.set), so the page offers Move to Applications instead."""
    path = Path(bundle).as_posix()  # (as_posix: these are Mac paths, but tested everywhere)
    return path.startswith("/Volumes/") or "/AppTranslocation/" in path


def place(bundle: Path, original: Path | None = None, home: Path | None = None,
          disk_image: bool = True) -> str | None:
    """Where the app runs from, in words for the question ("its disk
    image"), when it should offer to move; None anywhere else (in
    Applications, or somewhere chosen on purpose). `disk_image`: whether
    the /Volumes/… it's on is a disk image, not a disk plugged in."""
    home = home or Path.home()
    where = original or bundle
    if where.as_posix().startswith("/Volumes/"):
        return "its disk image" if disk_image else "another disk"
    downloads = home / "Downloads"
    if where.parent == downloads or downloads in where.parents:
        return "your Downloads folder"
    if translocated(where):  # where from, macOS didn't say
        return "where it was downloaded"
    return None


def original_bundle(bundle: Path, lookup=None) -> Path:
    """Where the app really is: for a translocated app, the place macOS
    copied it from (the disk image, or Downloads); otherwise `bundle`."""
    if not translocated(bundle):
        return bundle
    try:
        found = (lookup or _translocation_original)(bundle)
    except Exception as exc:  # an older macOS without the call, say
        logger.warning("Couldn't find where %s was opened from: %s", bundle, exc)
        found = None
    return Path(found) if found else bundle


def _translocation_original(bundle: Path) -> str | None:  # pragma: no cover - needs a Mac
    """SecTranslocateCreateOriginalPathForURL (macOS 10.12 on)."""
    import Foundation
    import objc

    security = Foundation.NSBundle.bundleWithPath_("/System/Library/Frameworks/Security.framework")
    found: dict = {}
    objc.loadBundleFunctions(security, found, [("SecTranslocateCreateOriginalPathForURL", b"@@o^@")])
    url, _error = found["SecTranslocateCreateOriginalPathForURL"](Foundation.NSURL.fileURLWithPath_(str(bundle)), None)
    return str(url.path()) if url is not None else None


def applications_folder(home: Path | None = None, override: str | None = None) -> Path:
    """/Applications, or ~/Applications for someone who can't write there."""
    if override:
        return Path(override)
    system = Path("/Applications")
    if os.access(system, os.W_OK):
        return system
    return (home or Path.home()) / "Applications"


def bundle_version(bundle: Path) -> str | None:
    try:
        with open(bundle / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f).get("CFBundleShortVersionString")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def volume_of(path: Path) -> Path | None:
    """The disk image's mount point (/Volumes/Station Studio) for an app
    on it, else None."""
    parts = PurePosixPath(path.as_posix()).parts
    if len(parts) > 2 and parts[0] == "/" and parts[1] == "Volumes":
        return Path("/", parts[1], parts[2])
    return None


def disk_image_mounts(run=subprocess.run) -> set[str]:
    """Where the disk images open now are (/Volumes/Station Studio), from
    hdiutil: so a disk plugged in is never ejected."""
    try:
        out = run(["hdiutil", "info", "-plist"], check=True, capture_output=True, timeout=30).stdout
        info = plistlib.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, plistlib.InvalidFileException) as exc:
        logger.warning("Couldn't list the disk images open: %s", exc)
        return set()
    return {str(e["mount-point"]) for image in info.get("images", []) for e in image.get("system-entities", [])
            if e.get("mount-point")}


def default_trash(path: Path) -> Path:  # pragma: no cover - needs a Mac
    """Into the Trash, where the person can get it back; returns where it
    went."""
    import Foundation

    ok, url, error = Foundation.NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        Foundation.NSURL.fileURLWithPath_(str(path)), None, None)
    if not ok:
        raise OSError(str(error.localizedDescription()) if error is not None else f"couldn't put {path} in the Trash")
    return Path(str(url.path())) if url is not None else path


class Move:
    """One move of `app` from `bundle` (where it runs) into `folder`."""

    def __init__(self, app: App, bundle: Path, folder: Path | None = None, home: Path | None = None,
                 lookup=None, run=subprocess.run, trash=None) -> None:
        self.app = app
        self.bundle = bundle
        self.home = home or Path.home()
        self.original = original_bundle(bundle, lookup)
        self.folder = folder or applications_folder(self.home)
        self.dest = self.folder / f"{app.name}.app"
        self._run = run
        self._trash = trash or default_trash
        volume = volume_of(self.original)
        # The disk image to eject once moved; None for a disk plugged in.
        self.disk_image = volume if volume and volume.as_posix() in disk_image_mounts(run) else None

    @property
    def place(self) -> str | None:
        return place(self.bundle, self.original, self.home, disk_image=self.disk_image is not None)

    @property
    def replacing(self) -> str | None:
        """The version of the copy already in Applications ("" when it
        can't be read), or None when there's none."""
        if not self.dest.exists():
            return None
        return bundle_version(self.dest) or ""

    def worth_asking(self) -> bool:
        """Not when Applications has a newer version already: that's
        probably an old disk image opened by mistake, and moving would put
        the older one in its place."""
        if self.place is None:
            return False
        there = self.replacing
        return not (there and updates.is_newer(there, self.app.version))

    def newer_there(self) -> str | None:
        """What to say instead of asking, when Applications has a newer
        version already (see worth_asking); else None."""
        there = self.replacing
        if self.place is None or not there or not updates.is_newer(there, self.app.version):
            return None
        return (f"{self.app.name} {there} is in your Applications folder already, newer than this "
                f"{self.app.version}. Quit this one and open that one instead.")

    def question(self) -> tuple[str, str]:
        """The dialog's message and detail."""
        name = self.app.name
        detail = (f"It's open from {self.place}, where Update now and start at login can't work. "
                  f"{name} moves into your Applications folder and opens again from there.")
        there = self.replacing
        if there is not None:
            detail += (f" The {name} {there} already there goes in the Trash." if there and there != self.app.version
                       else " The copy already there goes in the Trash.")
        return f"Move {name} to your Applications folder?", detail

    @property
    def staged(self) -> Path:
        """Where the copy is made, beside where it goes."""
        return self.folder / f".{self.app.name} moving.app"

    def stage(self) -> None:
        """Copy the app in beside where it goes, without the quarantine
        flag, and check it came out whole: the slow part, and the one that
        can fail (a full disk, say), done before anything else is quit."""
        source = self.original if self.original.exists() else self.bundle
        new = self.staged
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(new, ignore_errors=True)
            self._run(["ditto", str(source), str(new)], check=True, capture_output=True, timeout=300)
            # Opened and allowed already: without this, macOS would run the
            # moved copy from somewhere else again (App Translocation).
            self._run(["xattr", "-dr", QUARANTINE, str(new)], capture_output=True, timeout=60)
            if bundle_version(new) != self.app.version:
                raise MoveError(f"The copy in {self.folder} didn't come out whole.")
        except subprocess.CalledProcessError as exc:
            shutil.rmtree(new, ignore_errors=True)
            said = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            said = said.strip()
            raise MoveError(f"Couldn't copy {self.app.name} into {self.folder}"
                            + (f" ({said})." if said else ".")) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            shutil.rmtree(new, ignore_errors=True)
            raise MoveError(f"Couldn't move {self.app.name} into {self.folder} ({exc}).") from exc
        except MoveError:
            shutil.rmtree(new, ignore_errors=True)
            raise

    def swap(self) -> Path:
        """Put the staged copy in place, the one there before going in the
        Trash (and coming back if the new one can't take its place); once
        any other copy has quit. Returns where the moved app is."""
        new = self.staged
        try:
            binned = self._trash(self.dest) if self.dest.exists() else None
            try:
                new.rename(self.dest)
            except OSError:
                if binned and binned.exists() and not self.dest.exists():
                    shutil.move(str(binned), str(self.dest))  # back out of the Trash, as it was
                raise
        except OSError as exc:
            shutil.rmtree(new, ignore_errors=True)
            raise MoveError(f"Couldn't move {self.app.name} into {self.folder} ({exc}).") from exc
        return self.dest

    def unstage(self) -> None:
        """Throw away a staged copy that won't be used."""
        shutil.rmtree(self.staged, ignore_errors=True)

    def copy(self) -> Path:
        """stage() then swap(), for when nothing else needs quitting."""
        self.stage()
        return self.swap()

    def trash_original(self) -> None:
        """Put the one in Downloads in the Trash (a move, not a second
        copy); a disk image is ejected instead (reopen_script), and one on
        a disk plugged in is left there. Done last, just before the app
        quits, since the app is running from it."""
        if volume_of(self.original) is not None or translocated(self.original) or self.original == self.dest:
            return
        if not self.original.exists():
            return
        try:
            self._trash(self.original)
        except OSError as exc:
            logger.warning("Couldn't put %s in the Trash: %s", self.original, exc)

    def reopen_script(self, pid: int) -> str:
        """Shell script run once the app (process `pid`) has quit: ejects
        the disk image it came from, if it did, and opens the moved app
        (without the answers a test gave this one: see answer_from)."""
        q = shlex.quote
        image = self.disk_image
        eject = (f"for n in 1 2 3 4 5 6 7 8 9 10; do hdiutil detach {q(image.as_posix())} -quiet && break; sleep 1; done\n"
                 if image else "")
        forget = f"unset {self.app.env_prefix}_MOVE {self.app.env_prefix}_APPLICATIONS\n" if self.app.env_prefix else ""
        return f"""#!/bin/sh
i=0
while kill -0 {pid} 2>/dev/null && [ $i -lt 300 ]; do sleep 0.2; i=$((i+1)); done
{eject}{forget}/usr/bin/open {q(self.dest.as_posix())}
rm -f "$0"
"""

    def reopen_after(self, pid: int, launch=None) -> None:
        """Start the script that reopens the app once `pid` has gone."""
        from station_appkit.selfupdate import detached

        fd, name = tempfile.mkstemp(prefix=f"{self.app.temp_prefix}-move-", suffix=".sh")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(self.reopen_script(pid))
        (launch or detached)(["/bin/sh", name])


def wait_gone(pids: list[int], seconds: float, alive=None, sleep=time.sleep) -> bool:
    """Whether every process in `pids` has ended within `seconds`."""
    alive = alive or _alive
    deadline = time.monotonic() + seconds
    while any(alive(p) for p in pids):
        if time.monotonic() > deadline:
            return False
        sleep(0.2)
    return True


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def quit_other_copies(app: App, wait: float = QUIT_WAIT) -> None:  # pragma: no cover - needs a Mac
    """Ask any other copy of the app that's open (with its window) to
    quit, as its Quit does, and wait for it: its helper stops with it."""
    import AppKit

    me = AppKit.NSRunningApplication.currentApplication()
    ident = AppKit.NSBundle.mainBundle().bundleIdentifier()
    if not ident:
        return
    others = [a for a in AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(ident)
              if a.processIdentifier() != me.processIdentifier()]
    for other in others:
        other.terminate()
    if not wait_gone([a.processIdentifier() for a in others], wait):
        raise MoveError(f"The other {app.name} that's open didn't quit. Quit it, then try again.")


def answer_from(app: App, env=None) -> str | None:
    """<ENV_PREFIX>_MOVE (move or stay) answers instead of the dialog, and
    <ENV_PREFIX>_APPLICATIONS says where to (offer): for the installers
    workflow's check of the disk image. The moved app doesn't get them."""
    env = os.environ if env is None else env
    answer = env.get(f"{app.env_prefix}_MOVE", "").strip().lower() if app.env_prefix else ""
    return answer if answer in ("move", "stay") else None


def ask(app: App, message: str, detail: str) -> bool:  # pragma: no cover - needs a Mac
    """Move and Reopen, or Not Now."""
    import AppKit

    application = AppKit.NSApplication.sharedApplication()
    application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    application.activateIgnoringOtherApps_(True)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(message)
    alert.setInformativeText_(detail)
    alert.addButtonWithTitle_("Move and Reopen")  # Return
    alert.addButtonWithTitle_("Not Now").setKeyEquivalent_("\x1b")  # Esc
    return alert.runModal() == AppKit.NSAlertFirstButtonReturn


def tell(app: App, message: str, detail: str) -> None:  # pragma: no cover - needs a Mac
    import AppKit

    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(message)
    alert.setInformativeText_(detail)
    alert.addButtonWithTitle_("OK")
    alert.runModal()


def offer(app: App, bundle: Path | None, quit_running=lambda: None, env=None, move=None,
          asker=None, teller=None, quit_others=None, pid: int | None = None) -> bool:
    """On opening, before the helper starts: ask, and if the answer is
    Move, move the app and arrange for it to open again from
    Applications. True when the caller should exit now (the moved app
    opens once it has); False to carry on as usual, where it is.

    `quit_running()` stops a copy of the app answering at its address
    without a window of its own (started at login, say)."""
    env = os.environ if env is None else env
    if bundle is None:
        return False
    try:
        move = move or Move(app, bundle, folder=Path(env[f"{app.env_prefix}_APPLICATIONS"])
                            if app.env_prefix and env.get(f"{app.env_prefix}_APPLICATIONS") else None)
        if not move.worth_asking():
            return False
        answer = answer_from(app, env)
        if answer is None:
            if app.env_prefix and env.get(f"{app.env_prefix}_SELFTEST"):
                return False  # the build's own check: nobody to answer
            answer = "move" if (asker or ask)(app, *move.question()) else "stay"
        if answer != "move":
            logger.info("%s stays in %s for now", app.name, move.original.parent)
            return False
        move.stage()
        (quit_others or quit_other_copies)(app)
        quit_running()
        dest = move.swap()
        move.reopen_after(os.getpid() if pid is None else pid)
        move.trash_original()
    except MoveError as exc:
        logger.warning("Moving %s failed: %s", app.name, exc)
        if move is not None:
            move.unstage()
        if not answer_from(app, env):
            (teller or tell)(app, f"Couldn't move {app.name}",
                             f"{exc} You can drag {app.name} into Applications yourself, then open it from there.")
        return False
    except Exception:  # never stop the app opening over this
        logger.exception("Moving %s failed", app.name)
        if move is not None:
            move.unstage()
        return False
    logger.info("Moved %s to %s; it opens from there once this has quit", app.name, dest)
    return True
