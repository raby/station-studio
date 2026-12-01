"""Move to Applications (station_appkit/macmove.py): when the app offers,
what the question says, the copy, and the script that reopens it. The
dialog itself, and macOS's own calls, are checked on a Mac (each app's
installers workflow moves the app out of its disk image)."""
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

from station_appkit import App, macmove

APP = App(name="Station Test", slug="StationTest", tag_prefix="test-v", version="1.2.0", port=8123,
          mac_helper="station-test-server", env_prefix="STATION_TEST")


def make_app(folder: Path, version: str = "1.2.0", name: str = "Station Test.app") -> Path:
    bundle = folder / name
    (bundle / "Contents" / "MacOS").mkdir(parents=True)
    with open(bundle / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleShortVersionString": version}, f)
    (bundle / "Contents" / "MacOS" / "Station Test").write_text("app")
    return bundle


class Runner:
    """ditto, xattr and hdiutil info, as far as a test needs them. The disk
    images open are `images` (mount points)."""

    def __init__(self, fail: str | None = None, images=("/Volumes/Station Test",)):
        self.calls = []
        self.fail = fail
        self.images = images

    def __call__(self, cmd, **kwargs):
        if cmd[:2] == ["hdiutil", "info"]:
            entities = [{"mount-point": m} for m in self.images]
            return subprocess.CompletedProcess(cmd, 0, stdout=plistlib.dumps(
                {"images": [{"system-entities": [{"content-hint": "GUID_partition_scheme"}, *entities]}]}))
        self.calls.append(cmd)
        if cmd[0] == self.fail:
            raise subprocess.CalledProcessError(1, cmd, stderr=b"ditto: No space left on device\n")
        if cmd[0] == "ditto":
            shutil.copytree(cmd[1], cmd[2])
        return subprocess.CompletedProcess(cmd, 0)


class Trash:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(exist_ok=True)
        self.binned = []

    def __call__(self, path: Path) -> Path:
        self.binned.append(path)
        there = self.folder / f"{len(self.binned)} {path.name}"
        shutil.move(str(path), str(there))
        return there


@pytest.fixture
def home(tmp_path):
    (tmp_path / "home" / "Downloads").mkdir(parents=True)
    return tmp_path / "home"


def test_where_it_cant_update():
    assert macmove.cannot_update_here("/Volumes/Station Test/Station Test.app")
    assert macmove.cannot_update_here(Path("/private/var/folders/x/T/AppTranslocation/ABC/d/Station Test.app"))
    assert not macmove.cannot_update_here("/Applications/Station Test.app")
    assert not macmove.cannot_update_here("/Users/me/Downloads/Station Test.app")  # it can, it just shouldn't stay


def test_where_it_offers_to_move(home):
    assert macmove.place(Path("/Volumes/Station Test/Station Test.app"), home=home) == "its disk image"
    assert macmove.place(home / "Downloads" / "Station Test.app", home=home) == "your Downloads folder"
    assert macmove.place(home / "Downloads" / "unzipped" / "Station Test.app", home=home) == "your Downloads folder"
    moved_copy = Path("/private/var/folders/x/T/AppTranslocation/ABC/d/Station Test.app")
    assert macmove.place(moved_copy, home / "Downloads" / "Station Test.app", home=home) == "your Downloads folder"
    assert macmove.place(moved_copy, Path("/Volumes/Station Test/Station Test.app"), home=home) == "its disk image"
    assert macmove.place(moved_copy, home=home) == "where it was downloaded"  # macOS didn't say where from
    # Somewhere chosen on purpose: no question.
    assert macmove.place(Path("/Applications/Station Test.app"), home=home) is None
    assert macmove.place(home / "Applications" / "Station Test.app", home=home) is None
    assert macmove.place(home / "Tools" / "Station Test.app", home=home) is None


def test_a_translocated_app_is_found_where_it_came_from(home):
    moved_copy = Path("/private/var/folders/x/T/AppTranslocation/ABC/d/Station Test.app")
    real = home / "Downloads" / "Station Test.app"
    assert macmove.original_bundle(moved_copy, lambda b: str(real)) == real
    assert macmove.original_bundle(moved_copy, lambda b: None) == moved_copy

    def broken(b):
        raise OSError("no such call")

    assert macmove.original_bundle(moved_copy, broken) == moved_copy
    assert macmove.original_bundle(real, broken) == real  # not asked about


def test_the_folder_it_moves_to(home, monkeypatch):
    monkeypatch.setattr(macmove.os, "access", lambda path, mode: True)
    assert macmove.applications_folder(home) == Path("/Applications")
    monkeypatch.setattr(macmove.os, "access", lambda path, mode: False)
    assert macmove.applications_folder(home) == home / "Applications"  # can't write to /Applications
    assert macmove.applications_folder(home, override="/tmp/apps") == Path("/tmp/apps")


def test_the_disk_image_it_came_from():
    assert macmove.volume_of(Path("/Volumes/Station Test/Station Test.app")) == Path("/Volumes/Station Test")
    assert macmove.volume_of(Path("/Volumes/Station Test/more/Station Test.app")) == Path("/Volumes/Station Test")
    assert macmove.volume_of(Path("/Users/me/Downloads/Station Test.app")) is None


def mover(home, tmp_path, bundle, run=None, **kwargs):
    return macmove.Move(APP, bundle, folder=tmp_path / "Applications", home=home, run=run or Runner(),
                        trash=kwargs.pop("trash", None) or Trash(tmp_path / "Trash"), **kwargs)


def test_the_question(home, tmp_path):
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    message, detail = move.question()
    assert message == "Move Station Test to your Applications folder?"
    assert detail == ("It's open from your Downloads folder, where Update now and start at login can't work. "
                      "Station Test moves into your Applications folder and opens again from there.")
    assert move.worth_asking()
    make_app(tmp_path / "Applications", version="1.1.0")
    assert move.question()[1].endswith(" The Station Test 1.1.0 already there goes in the Trash.")
    assert move.worth_asking()


def test_the_question_when_the_same_version_is_there(home, tmp_path):
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    make_app(tmp_path / "Applications")
    assert move.question()[1].endswith(" The copy already there goes in the Trash.")


def test_no_question_when_applications_has_a_newer_one(home, tmp_path):
    # An old disk image opened by mistake: moving would put the older one in place.
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    make_app(tmp_path / "Applications", version="1.3.0")
    assert not move.worth_asking()


def test_what_to_say_when_applications_has_a_newer_one(home, tmp_path):
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    assert move.newer_there() is None  # nothing there
    make_app(tmp_path / "Applications", version="1.2.0")
    assert move.newer_there() is None  # the same version: ask, as usual
    shutil.rmtree(tmp_path / "Applications" / "Station Test.app")
    make_app(tmp_path / "Applications", version="1.3.0")
    assert move.newer_there() == ("Station Test 1.3.0 is in your Applications folder already, newer than this "
                                  "1.2.0. Quit this one and open that one instead.")


def test_no_question_in_applications(home, tmp_path):
    move = mover(home, tmp_path, make_app(tmp_path / "Applications"))
    assert move.place is None and not move.worth_asking()


def test_moving_copies_without_quarantine_and_bins_the_download(home, tmp_path):
    run = Runner()
    trash = Trash(tmp_path / "Trash")
    bundle = make_app(home / "Downloads")
    move = mover(home, tmp_path, bundle, run=run, trash=trash)
    dest = move.copy()
    assert dest == tmp_path / "Applications" / "Station Test.app"
    assert (dest / "Contents" / "MacOS" / "Station Test").read_text() == "app"
    staged = str(tmp_path / "Applications" / ".Station Test moving.app")
    assert run.calls == [["ditto", str(bundle), staged], ["xattr", "-dr", "com.apple.quarantine", staged]]
    assert bundle.exists()  # still running from it
    move.trash_original()
    assert trash.binned == [bundle] and not bundle.exists()


def test_moving_replaces_the_copy_in_applications(home, tmp_path):
    trash = Trash(tmp_path / "Trash")
    old = make_app(tmp_path / "Applications", version="1.1.0")
    move = mover(home, tmp_path, make_app(home / "Downloads"), trash=trash)
    move.copy()
    assert macmove.bundle_version(old) == "1.2.0"
    assert trash.binned == [old]
    assert macmove.bundle_version(tmp_path / "Trash" / "1 Station Test.app") == "1.1.0"  # back from the Trash if need be
    assert not (tmp_path / "Applications" / ".Station Test moving.app").exists()


def test_a_translocated_app_is_copied_from_where_it_really_is(home, tmp_path):
    real = make_app(home / "Downloads")
    moved_copy = tmp_path / "AppTranslocation" / "ABC" / "d" / "Station Test.app"
    run = Runner()
    move = mover(home, tmp_path, moved_copy, run=run, lookup=lambda b: str(real))
    assert move.place == "your Downloads folder"
    move.copy()
    assert run.calls[0][1] == str(real)


def test_the_disk_image_is_left_alone(home, tmp_path, monkeypatch):
    trash = Trash(tmp_path / "Trash")
    move = mover(home, tmp_path, Path("/Volumes/Station Test/Station Test.app"), trash=trash)
    assert move.disk_image == Path("/Volumes/Station Test")
    move.trash_original()  # ejected instead, once the app has quit
    assert trash.binned == []


def test_a_failed_copy_says_why_and_leaves_nothing_behind(home, tmp_path):
    old = make_app(tmp_path / "Applications", version="1.1.0")
    move = mover(home, tmp_path, make_app(home / "Downloads"), run=Runner(fail="ditto"))
    with pytest.raises(macmove.MoveError, match=r"Couldn't copy Station Test into .*Applications "
                                                r"\(ditto: No space left on device\)\."):
        move.copy()
    assert macmove.bundle_version(old) == "1.1.0"
    assert not (tmp_path / "Applications" / ".Station Test moving.app").exists()


def test_a_copy_that_isnt_whole_isnt_used(home, tmp_path):
    def half(cmd, **kwargs):
        if cmd[0] == "ditto":
            Path(cmd[2]).mkdir(parents=True)
        return subprocess.CompletedProcess(cmd, 0)

    old = make_app(tmp_path / "Applications", version="1.1.0")
    move = mover(home, tmp_path, make_app(home / "Downloads"), run=half)
    with pytest.raises(macmove.MoveError, match="didn't come out whole"):
        move.copy()
    assert macmove.bundle_version(old) == "1.1.0"
    assert not (tmp_path / "Applications" / ".Station Test moving.app").exists()


def test_a_copy_that_cant_go_in_place_says_why(home, tmp_path):
    def refuse(path):
        raise OSError("Permission denied")

    make_app(tmp_path / "Applications", version="1.1.0")
    move = mover(home, tmp_path, make_app(home / "Downloads"), trash=refuse)
    with pytest.raises(macmove.MoveError, match=r"Couldn't move Station Test into .* \(Permission denied\)\."):
        move.copy()


def test_the_download_staying_put_is_only_logged(home, tmp_path, caplog):
    def refuse(path):
        raise OSError("Permission denied")

    move = mover(home, tmp_path, make_app(home / "Downloads"), trash=refuse)
    move.copy()
    move.trash_original()
    assert "Couldn't put" in caplog.text


def test_the_reopen_script_ejects_the_disk_image_and_opens_the_moved_app(home, tmp_path):
    move = mover(home, tmp_path, Path("/Volumes/Station Test/Station Test.app"))
    script = move.reopen_script(4321)
    assert "kill -0 4321" in script
    assert "hdiutil detach '/Volumes/Station Test' -quiet" in script
    assert f"/usr/bin/open '{(tmp_path / 'Applications' / 'Station Test.app').as_posix()}'" in script
    assert script.index("hdiutil") < script.index("/usr/bin/open")


def test_a_disk_plugged_in_is_never_ejected(home, tmp_path):
    # /Volumes/Backup is a disk, not a disk image: the app on it is copied
    # into Applications and the disk, and the app on it, are left alone.
    trash = Trash(tmp_path / "Trash")
    move = mover(home, tmp_path, Path("/Volumes/Backup/Apps/Station Test.app"), trash=trash)
    assert move.disk_image is None
    assert move.place == "another disk"
    assert "It's open from another disk," in move.question()[1]
    assert "hdiutil" not in move.reopen_script(4321)
    move.trash_original()
    assert trash.binned == []


def test_the_disk_images_open_come_from_hdiutil():
    assert macmove.disk_image_mounts(Runner(images=("/Volumes/A", "/Volumes/B b"))) == {"/Volumes/A", "/Volumes/B b"}

    def broken(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd)

    assert macmove.disk_image_mounts(broken) == set()  # then nothing is ejected
    assert macmove.disk_image_mounts(lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=b"junk")) == set()


def test_the_reopen_script_doesnt_pass_on_a_tests_answers(home, tmp_path):
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    script = move.reopen_script(4321)
    assert "unset STATION_TEST_MOVE STATION_TEST_APPLICATIONS" in script
    assert script.index("unset") < script.index("/usr/bin/open")


def test_a_copy_that_cant_take_the_old_ones_place_puts_the_old_one_back(home, tmp_path, monkeypatch):
    trash = Trash(tmp_path / "Trash")
    old = make_app(tmp_path / "Applications", version="1.1.0")
    move = mover(home, tmp_path, make_app(home / "Downloads"), trash=trash)
    real_rename = Path.rename

    def refuse(self, target):
        if self.name == ".Station Test moving.app":
            raise OSError("Operation not permitted")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(macmove.MoveError, match=r"Couldn't move Station Test into .* \(Operation not permitted\)\."):
        move.copy()
    assert macmove.bundle_version(old) == "1.1.0"  # back out of the Trash
    assert not (tmp_path / "Applications" / ".Station Test moving.app").exists()


def test_the_reopen_script_from_downloads_has_nothing_to_eject(home, tmp_path):
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    script = move.reopen_script(4321)
    assert "hdiutil" not in script and "/usr/bin/open" in script


def test_the_reopen_script_runs_on_its_own(home, tmp_path):
    started = []
    move = mover(home, tmp_path, make_app(home / "Downloads"))
    move.reopen_after(4321, launch=started.append)
    [[sh, script]] = started
    assert sh == "/bin/sh"
    assert "kill -0 4321" in Path(script).read_text()
    Path(script).unlink()


def test_waiting_for_other_copies_to_quit():
    alive = {1: 3, 2: 1}

    def still(pid):
        alive[pid] -= 1
        return alive[pid] > 0

    assert macmove.wait_gone([1, 2], 5, alive=still, sleep=lambda s: None)
    assert not macmove.wait_gone([7], 0, alive=lambda pid: True, sleep=lambda s: None)
    assert macmove.wait_gone([], 0)


class Offer:
    """offer() with everything macOS does stood in for."""

    def __init__(self, home, tmp_path, bundle, answer=True, env=None, **kwargs):
        self.events = []
        self.move = mover(home, tmp_path, bundle, **kwargs)
        self.move.reopen_after = lambda pid, launch=None: self.events.append(("reopen", pid))
        trash = self.move.trash_original
        self.move.trash_original = lambda: (self.events.append("trash"), trash())
        self.answer = answer
        self.env = {} if env is None else env

    def __call__(self):
        return macmove.offer(
            APP, self.move.bundle, env=self.env, move=self.move, pid=99,
            quit_running=lambda: self.events.append("quit running"),
            quit_others=lambda app: self.events.append("quit others"),
            asker=lambda app, message, detail: self.events.append(("ask", message)) or self.answer,
            teller=lambda app, message, detail: self.events.append(("tell", message, detail)))


def test_offer_moves_when_asked_to(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"))
    stage = offer.move.stage
    offer.move.stage = lambda: (offer.events.append("stage"), stage())
    assert offer() is True
    assert offer.events == [("ask", "Move Station Test to your Applications folder?"),
                            "stage", "quit others", "quit running", ("reopen", 99), "trash"]
    assert (tmp_path / "Applications" / "Station Test.app").exists()


def test_not_now_carries_on(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"), answer=False)
    assert offer() is False
    assert offer.events == [("ask", "Move Station Test to your Applications folder?")]
    assert not (tmp_path / "Applications").exists()


def test_no_offer_in_applications_or_outside_the_app(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(tmp_path / "Applications"))
    assert offer() is False and offer.events == []
    assert macmove.offer(APP, None) is False


def test_the_builds_own_check_isnt_asked(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"), env={"STATION_TEST_SELFTEST": "/tmp/report.json"})
    assert offer() is False and offer.events == []


def test_the_answer_can_come_from_the_environment(home, tmp_path):
    # As the installers workflow's check of the disk image answers.
    offer = Offer(home, tmp_path, make_app(home / "Downloads"),
                  env={"STATION_TEST_MOVE": "move", "STATION_TEST_SELFTEST": "/tmp/report.json"})
    assert offer() is True
    assert ("ask", "Move Station Test to your Applications folder?") not in offer.events
    stay = Offer(home, tmp_path, make_app(home / "Downloads" / "again"), env={"STATION_TEST_MOVE": "stay"})
    assert stay() is False and stay.events == []
    assert macmove.answer_from(APP, {"STATION_TEST_MOVE": "maybe"}) is None


def test_a_failed_move_says_so_and_carries_on(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"), run=Runner(fail="ditto"))
    assert offer() is False
    assert "quit others" not in offer.events and "quit running" not in offer.events  # the copy failed first
    tell = offer.events[-1]
    assert tell[0] == "tell" and tell[1] == "Couldn't move Station Test"
    assert tell[2].endswith("You can drag Station Test into Applications yourself, then open it from there.")
    assert ("reopen", 99) not in offer.events


def test_another_copy_that_wont_quit_stops_the_move(home, tmp_path):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"))

    def wont(app):
        raise macmove.MoveError("The other Station Test that's open didn't quit. Quit it, then try again.")

    result = macmove.offer(APP, offer.move.bundle, env={}, move=offer.move, quit_others=wont,
                           asker=lambda *a: True, teller=lambda app, m, d: offer.events.append(d))
    assert result is False
    assert offer.events[-1].startswith("The other Station Test that's open didn't quit.")
    assert not (tmp_path / "Applications" / ".Station Test moving.app").exists()  # the copy thrown away
    assert not (tmp_path / "Applications" / "Station Test.app").exists()


def test_anything_unexpected_never_stops_the_app_opening(home, tmp_path, caplog):
    offer = Offer(home, tmp_path, make_app(home / "Downloads"))

    def broken():
        raise RuntimeError("boom")

    assert macmove.offer(APP, offer.move.bundle, env={}, move=offer.move, quit_running=broken,
                         quit_others=lambda app: None, asker=lambda *a: True) is False
    assert "Moving Station Test failed" in caplog.text
