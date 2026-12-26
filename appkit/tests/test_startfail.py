"""station_appkit.startfail: saying why an app couldn't start."""
from __future__ import annotations

import os
import time

from station_appkit import startfail


def test_a_helpers_note_is_read_once_by_the_app_waiting_for_it(tmp_path):
    startfail.note(tmp_path, "Something else is using port 8001.")
    assert startfail.take(tmp_path) == "Something else is using port 8001."
    assert startfail.take(tmp_path) is None  # taken: not shown again


def test_an_old_note_is_from_another_start(tmp_path):
    startfail.note(tmp_path, "from yesterday")
    old = time.time() - startfail.FRESH - 5
    os.utime(tmp_path / startfail.FILE, (old, old))
    assert startfail.take(tmp_path) is None
    assert not (tmp_path / startfail.FILE).exists()  # and gone


def test_clear_before_a_start_leaves_no_note_to_mistake(tmp_path):
    startfail.note(tmp_path, "earlier")
    startfail.clear(tmp_path)
    startfail.clear(tmp_path)  # none there: fine
    assert startfail.take(tmp_path) is None


def test_a_note_is_left_even_before_the_data_folder_exists(tmp_path):
    startfail.note(tmp_path / "first-start", "why")
    assert startfail.take(tmp_path / "first-start") == "why"


def test_a_note_that_cant_be_written_doesnt_stop_anything(tmp_path):
    (tmp_path / "a-file").write_text("")
    startfail.note(tmp_path / "a-file", "why")  # not a folder: logged, not raised


class Helper:
    def __init__(self, stops_after=None):
        self.polls, self.stops_after = 0, stops_after

    def poll(self):
        self.polls += 1
        return 1 if self.stops_after is not None and self.polls >= self.stops_after else None


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_waiting_ends_when_it_answers():
    clock, answers = Clock(), iter([False, False, True])
    assert startfail.wait_for_helper(lambda: next(answers), Helper(), 90, clock=clock, sleep=clock.sleep)
    assert clock.t < 1


def test_waiting_ends_at_once_when_the_helper_stops_without_answering():
    clock = Clock()
    assert not startfail.wait_for_helper(lambda: False, Helper(stops_after=2), 90, clock=clock, sleep=clock.sleep)
    assert clock.t < 1  # not the 90 seconds


def test_a_helper_that_stops_because_another_copy_answers_is_fine():
    answers = iter([False, True])
    assert startfail.wait_for_helper(lambda: next(answers), Helper(stops_after=1), 90)


def test_waiting_gives_up_when_time_runs_out():
    clock = Clock()
    assert not startfail.wait_for_helper(lambda: False, None, 5, clock=clock, sleep=clock.sleep)
    assert 5 <= clock.t < 5.5


def test_tell_shows_a_dialog_in_the_downloaded_app_with_where_the_log_is(tmp_path, capsys):
    shown = []
    startfail.tell("Station Studio", "Port 8001 is taken.", tmp_path / "station-studio.log",
                   show=lambda title, detail: shown.append((title, detail)), frozen=True)
    assert shown == [("Station Studio couldn't start",
                      f"Port 8001 is taken.\n\nMore in its log: {tmp_path / 'station-studio.log'}")]
    assert capsys.readouterr().err == ""


def test_tell_writes_to_the_terminal_otherwise(capsys):
    startfail.tell("Station Player", "Port 8765 is taken.", frozen=False)
    assert capsys.readouterr().err == "Station Player couldn't start: Port 8765 is taken.\n"


def test_a_dialog_that_fails_is_logged_not_raised(caplog):
    def broken(title, detail):
        raise RuntimeError("no window server")

    startfail.tell("Station Server", "why", show=broken, frozen=True)
    assert "Couldn't show why Station Server couldn't start" in caplog.text


def test_only_a_helper_someone_waits_for_leaves_a_note(tmp_path, monkeypatch):
    shown = []
    show = lambda title, detail: shown.append(detail)  # noqa: E731
    # Started at login or by Update now: nobody's waiting, so it says why itself.
    monkeypatch.setattr(startfail, "_waited_on", False)
    startfail.fail(tmp_path, "Station Server", "port taken", show=show, frozen=True)
    assert shown == ["port taken"] and startfail.take(tmp_path) is None
    # Started by the app, which waits: it leaves why for that app.
    monkeypatch.setattr(startfail, "_waited_on", True)
    startfail.fail(tmp_path, "Station Server", "port taken", show=show, frozen=True)
    assert shown == ["port taken"] and startfail.take(tmp_path) == "port taken"


def test_the_waiting_mark_is_read_once_and_not_passed_on(monkeypatch):
    import importlib

    monkeypatch.setenv(startfail.WAITED_ON, "1")
    fresh = importlib.reload(startfail)
    try:
        assert fresh.waited_on() and startfail.WAITED_ON not in os.environ
        assert fresh.waiting_env() == {fresh.WAITED_ON: "1"}
    finally:
        importlib.reload(startfail)  # as it was: nobody waiting
    assert not startfail.waited_on()


def test_what_an_app_starts_later_isnt_taken_to_be_waited_on(monkeypatch):
    from station_appkit import selfupdate

    started = {}
    monkeypatch.setenv(startfail.WAITED_ON, "1")  # as if it had stayed in the environment
    monkeypatch.setattr(selfupdate.subprocess, "Popen", lambda cmd, env, **kw: started.update(env))
    selfupdate.detached(["new-version"], env={"STATION_SERVER_CHILD": "1"})
    assert startfail.WAITED_ON not in started and started["STATION_SERVER_CHILD"] == "1"


def test_a_start_tried_again_by_itself_says_the_same_reason_once_an_hour(tmp_path, caplog):
    shown = []
    show = lambda title, detail: shown.append(detail)  # noqa: E731
    say = lambda reason, at: startfail.fail(tmp_path, "Station Server", reason, helper=False, quiet_repeats=True,  # noqa: E731
                                            now=at, show=show, frozen=True)
    say("port taken", 1000)
    say("port taken", 1030)  # launchd tries again 30 seconds later
    assert shown == ["port taken"]
    assert "said already, within the hour" in caplog.text
    say("can't read its settings", 1060)  # another reason is said
    say("can't read its settings", 1000 + 3700)  # and after an hour, again
    assert shown == ["port taken", "can't read its settings", "can't read its settings"]
    # Opened by someone (not tried again by itself): always said.
    startfail.fail(tmp_path, "Station Server", "can't read its settings", helper=False, now=3800, show=show, frozen=True)
    assert len(shown) == 4


def test_fail_tells_now_or_as_a_helper_leaves_a_note_for_its_opener(tmp_path):
    shown = []
    show = lambda title, detail: shown.append(title)  # noqa: E731
    assert startfail.fail(tmp_path, "Station Studio", "why", show=show, frozen=True) == 1
    assert shown == ["Station Studio couldn't start"]
    assert startfail.take(tmp_path) is None  # no note left behind: nobody to read it
    assert startfail.fail(tmp_path, "Station Studio", "why again", helper=True, show=show, frozen=True) == 1
    assert shown == ["Station Studio couldn't start"]  # the helper leaves it to its opener
    assert startfail.take(tmp_path) == "why again"


class _Helper:
    def __init__(self, code):
        self.code = code

    def poll(self):
        return self.code


def test_why_not_gives_the_note_first(tmp_path):
    startfail.note(tmp_path, "Port 8765 is taken.")
    assert startfail.why_not(tmp_path, _Helper(1), "a minute") == "Port 8765 is taken."
    assert not (tmp_path / startfail.FILE).exists()


def test_why_not_says_a_helper_stopped_without_a_note(tmp_path):
    assert startfail.why_not(tmp_path, _Helper(-9), "a minute") == (
        "It stopped as it started (exit code -9), before it could say why.")


def test_why_not_says_a_helper_still_running_may_yet_answer(tmp_path):
    why = startfail.why_not(tmp_path, _Helper(None), "90 seconds")
    assert why.startswith("It didn't answer within 90 seconds of starting. It may still be starting")
    assert startfail.why_not(tmp_path, None, "a minute").startswith("It didn't answer within a minute")


def test_unexpected_names_an_error_that_has_no_message():
    assert startfail.unexpected(ValueError("bad state")) == "Something went wrong as it started: bad state"
    assert startfail.unexpected(KeyError()) == "Something went wrong as it started: KeyError"


def test_waiting_gives_a_plain_yes_or_no():
    # The helper stopped as another copy came to answer (its status, not True).
    answers = iter([None, {"version": "1"}])
    assert startfail.wait_for_helper(lambda: next(answers), _Helper(0), 5, sleep=lambda s: None) is True
