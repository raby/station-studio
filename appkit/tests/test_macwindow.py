"""The Mac window's Python side (station_appkit/macwindow.py), with
PyObjC stood in for (station_appkit.testing). What it draws is checked on
a Mac, by each app's installers workflow."""
import importlib

import pytest

from station_appkit import App
from station_appkit.testing import fake_pyobjc, page_call

APP = App(name="Station Test", slug="StationTest", tag_prefix="test-v", version="1.2.0", port=8123,
          mac_helper="station-test-server", env_prefix="STATION_TEST")


@pytest.fixture
def mac():
    with fake_pyobjc() as fake:
        mod = importlib.import_module("station_appkit.macwindow")

        class TestAppWindow(mod.StationAppWindow):
            APP = APP

        fake.module, fake.Window = mod, TestAppWindow
        yield fake


def window(mac, **opts):
    win = mac.Window.alloc().initWithURL_options_("http://127.0.0.1:8123/", {"quit_server": lambda: None, **opts})
    win.ran = []
    win.js = lambda code, done=None: win.ran.append(code)
    return win


def test_the_page_is_told_where_to_go(mac):
    win = window(mac)
    win.openSettings_(None)
    win.openUpdates_(None)
    win.openHelp_(None)
    assert [page_call(code) for code in win.ran] == ['go("settings")', 'go("settings", "updates")', 'go("help")']
    assert page_call("1 + 1") == "1 + 1"


def test_menus_and_dock_build(mac):
    win = window(mac)
    win.buildMenus()
    assert win.appMenus() == [] and win.viewItems() == [] and win.dockItems() == []
    win.applicationDockMenu_(None)
    mac.AppKit.NSApplication.sharedApplication().setMainMenu_.assert_called()


def test_the_window_has_the_apps_size_user_agent_and_title(mac):
    win = window(mac)
    win.buildWindow()
    mac.Foundation.NSMakeRect.assert_any_call(0, 0, 1280, 860)
    config = mac.WebKit.WKWebViewConfiguration.alloc().init()
    config.setApplicationNameForUserAgent_.assert_called_with("StationTestApp/1.2.0")
    config.setMediaTypesRequiringUserActionForPlayback_.assert_not_called()  # only for a music player
    assert win.autosaveName() == "Station Test window"


def test_only_its_own_address_stays_in_the_window(mac):
    win = window(mac)

    class URL:
        def __init__(self, scheme, host="", port=None):
            self._s, self._h, self._p = scheme, host, port

        def scheme(self):
            return self._s

        def host(self):
            return self._h

        def port(self):
            return self._p

    assert win.ours(None) and win.ours(URL("about")) and win.ours(URL("blob"))
    assert win.ours(URL("http", "127.0.0.1", 8123))
    assert not win.ours(URL("http", "127.0.0.1", 8124)) and not win.ours(URL("https", "github.com"))


def test_quit_on_the_page_quits_the_window(mac):
    win = window(mac)
    win.userContentController_didReceiveScriptMessage_(None, type("M", (), {"body": lambda self: "quit"})())
    assert win.stopped
    mac.AppKit.NSApplication.sharedApplication().terminate_.assert_called()


def test_quit_asks_first_then_stops_the_app(mac):
    stopped = []
    win = window(mac, quit_server=lambda: stopped.append(1))
    win.leaving = True
    assert win.applicationShouldTerminate_(None) == mac.module._TERMINATE_NOW
    win.leaving = False
    application = mac.AppKit.NSApplication.sharedApplication()
    assert win.applicationShouldTerminate_(application) == mac.module._TERMINATE_LATER
    # The question comes after the answer "later" has gone back.
    func, proceed = mac.AppHelper.callAfter.call_args.args
    assert func == win.beforeQuit
    proceed(False)
    application.replyToApplicationShouldTerminate_.assert_called_with(False)
    win.stopServer()
    assert stopped == [1] and win.stopped


def test_a_new_version_answering_reopens_the_window(mac, monkeypatch):
    win = window(mac)
    answers = iter(["1.1.0", "1.1.0", "1.3.0"])
    monkeypatch.setattr(mac.module.time, "sleep", lambda s: None)
    monkeypatch.setattr(win, "serverVersion", lambda: next(answers))
    win.watch()
    mac.AppHelper.callAfter.assert_called_with(win.restart)


def test_the_app_gone_for_good_closes_the_window(mac, monkeypatch):
    win = window(mac)
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(mac.module.time, "sleep", lambda s: None)
    monkeypatch.setattr(mac.module.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(win, "serverVersion", lambda: None)
    win.watch()
    assert win.stopped


def test_its_server_version_comes_from_its_status(mac, monkeypatch):
    win = window(mac)
    asked = []
    monkeypatch.setattr(mac.module, "get_json", lambda url: asked.append(url) or {"version": "1.2.0"})
    assert win.serverVersion() == "1.2.0" and asked == ["http://127.0.0.1:8123/api/app"]
    monkeypatch.setattr(mac.module, "get_json", lambda url: None)
    assert win.serverVersion() is None


# ---- what the window shows, and what it saves ------------------------------------


class URL:
    def __init__(self, text):
        from urllib.parse import urlparse
        self.text, self.parts = text, urlparse(text)

    def scheme(self):
        return self.parts.scheme

    def host(self):
        return self.parts.hostname

    def port(self):
        return self.parts.port

    def absoluteString(self):
        return self.text


class Reply:
    """An NSHTTPURLResponse, as much as the window asks of one."""

    def __init__(self, url, headers=None):
        self.url, self.headers = URL(url), {k.lower(): v for k, v in (headers or {}).items()}

    def URL(self):
        return self.url

    def valueForHTTPHeaderField_(self, name):
        return self.headers.get(name.lower())


class NavigationResponse:
    def __init__(self, reply, can_show=True, main=True):
        self.reply, self.can_show, self.main = reply, can_show, main

    def response(self):
        return self.reply

    def canShowMIMEType(self):
        return self.can_show

    def isForMainFrame(self):
        return self.main


def decide(win, response):
    answers = []
    win.webView_decidePolicyForNavigationResponse_decisionHandler_(None, response, answers.append)
    return answers


def test_attachments_and_unshowable_files_are_saved_not_shown(mac):
    win = window(mac)
    saved = []
    win.download = saved.append
    export = "http://127.0.0.1:8123/api/playlists/7/export"
    xml = {"Content-Type": "application/xml", "Content-Disposition": 'attachment; filename="020.xml"'}
    # An exported playlist: WebKit could show XML, but it's handed over to
    # save, so it goes to Downloads instead of taking the app's place.
    assert decide(win, NavigationResponse(Reply(export, xml))) == [mac.module._RESPONSE_CANCEL]
    assert saved == [export]
    # As before: a type WebKit can't show is saved too.
    assert decide(win, NavigationResponse(Reply("http://127.0.0.1:8123/log.zip"), can_show=False)) \
        == [mac.module._RESPONSE_CANCEL]
    # The app's pages, and anything in a frame, are shown.
    saved.clear()
    assert decide(win, NavigationResponse(Reply("http://127.0.0.1:8123/", {"Content-Type": "text/html"}))) \
        == [mac.module._RESPONSE_ALLOW]
    assert decide(win, NavigationResponse(Reply(export, xml), main=False)) == [mac.module._RESPONSE_ALLOW]
    assert decide(win, NavigationResponse(Reply(export, {"Content-Disposition": "inline"}))) \
        == [mac.module._RESPONSE_ALLOW]
    # Only the app's own server's files are fetched to save.
    assert decide(win, NavigationResponse(Reply("http://127.0.0.1:9999/x.xml", xml))) \
        == [mac.module._RESPONSE_ALLOW]
    assert saved == []


def test_attachment_and_header(mac):
    is_attachment, header = mac.module.is_attachment, mac.module.header
    assert is_attachment('attachment; filename="020.xml"') and is_attachment("  Attachment")
    assert not is_attachment("inline") and not is_attachment("") and not is_attachment(None)
    assert header(Reply("http://x/", {"Content-Disposition": "attachment"}), "content-disposition") == "attachment"
    assert header(Reply("http://x/"), "Content-Disposition") == ""
    assert header(object(), "Content-Disposition") == ""  # not an HTTP response


def answering(win, result):
    """The page answers each call with `result` (True: done; None: a page
    without the bridge yet; False: not a page at all, a file)."""
    win.ran = []
    win.js = lambda code, done=None: (win.ran.append(code), done and done(result))
    win.loaded = []
    win.home = lambda: win.loaded.append(win.url)


def test_a_menu_on_a_page_that_isnt_the_apps_brings_the_app_back(mac):
    win = window(mac)
    answering(win, False)  # the window is showing a file, say
    win.openSettings_(None)
    assert win.loaded == ["http://127.0.0.1:8123/"] and win.pending[0] == 'go("settings")'
    # Once the app's page has loaded, the call is made: once, with no
    # second trip home if the page still doesn't answer.
    win.webView_didFinishNavigation_(None, None)
    assert win.pending is None
    _, (delay, tell, call, bring_back), _ = mac.AppHelper.callLater.mock_calls[-1]
    assert (delay, call, bring_back) == (1.0, 'go("settings")', False)
    win.loaded.clear()
    tell(call, bring_back)
    assert win.loaded == []


def test_a_menu_while_the_page_loads_or_once_it_has_does_only_what_it_says(mac):
    for result in (True, None):
        win = window(mac)
        answering(win, result)
        win.openHelp_(None)
        assert win.loaded == [] and win.pending is None


def test_a_menu_whose_page_took_too_long_to_come_back_is_dropped(mac, monkeypatch):
    # The app's page couldn't load (the app restarting, say): the next page
    # to load much later doesn't get a Play/Pause chosen back then.
    win = window(mac)
    answering(win, False)
    clock = [1000.0]
    monkeypatch.setattr(mac.module.time, "monotonic", lambda: clock[0])
    win.openHelp_(None)
    assert win.pending == ('go("help")', 1000.0)
    clock[0] += mac.module.PENDING_FOR + 1
    calls = len(mac.AppHelper.callLater.mock_calls)
    win.webView_didFinishNavigation_(None, None)
    assert win.pending is None and len(mac.AppHelper.callLater.mock_calls) == calls


def test_the_page_sets_the_windows_appearance(mac):
    """Settings › General › Appearance: theme.js tells the window, so its title bar
    matches the page; match the computer hands it back to the Mac's."""
    win = window(mac)
    win.window = mac.AppKit.NSWindow.alloc().init()
    say = lambda body: win.userContentController_didReceiveScriptMessage_(  # noqa: E731
        None, type("M", (), {"body": lambda self: body})())
    named = mac.AppKit.NSAppearance.appearanceNamed_
    say("appearance:dark")
    named.assert_called_with(mac.AppKit.NSAppearanceNameDarkAqua)
    win.window.setAppearance_.assert_called_with(named.return_value)
    say("appearance:light")
    named.assert_called_with(mac.AppKit.NSAppearanceNameAqua)
    say("appearance:system")
    win.window.setAppearance_.assert_called_with(None)
    say("appearance:neon")  # anything else: the Mac's
    win.window.setAppearance_.assert_called_with(None)


def test_the_window_opens_in_the_saved_appearance(mac):
    """Before the page says, so a light Mac's window doesn't open light
    and then turn dark (dark when none is given, as theme.js has it)."""
    named = mac.AppKit.NSAppearance.appearanceNamed_
    window(mac).buildWindow()
    named.assert_called_with(mac.AppKit.NSAppearanceNameDarkAqua)
    win = window(mac, appearance="light")
    win.buildWindow()
    named.assert_called_with(mac.AppKit.NSAppearanceNameAqua)
    win = window(mac, appearance="system")
    win.buildWindow()
    win.window.setAppearance_.assert_called_with(None)  # the Mac's


# ---- Move to Applications (station_appkit/macmove.py) -------------------------------

def make_bundle(folder):
    import plistlib
    bundle = folder / "Station Test.app"
    (bundle / "Contents").mkdir(parents=True)
    with open(bundle / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleShortVersionString": "1.2.0"}, f)
    return bundle


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Path.home() on Windows
    (tmp_path / "Downloads").mkdir()
    return tmp_path / "Downloads"


def titles(mac):
    return [c.args[0] for c in mac.AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_.call_args_list]


def test_move_to_applications_is_offered_only_away_from_applications(mac, downloads, tmp_path):
    assert window(mac).mover() is None  # not the downloaded app
    installed = window(mac, bundle=make_bundle(tmp_path / "Applications"))
    assert installed.mover() is None
    installed.buildMenus()
    assert "Move to Applications…" not in titles(mac)
    win = window(mac, bundle=make_bundle(downloads))
    assert win.mover().place == "your Downloads folder"
    win.buildMenus()
    assert "Move to Applications…" in titles(mac)


def test_the_page_asks_for_the_move(mac):
    win = window(mac)
    asked = []
    win.moveToApplications_ = lambda sender: asked.append(sender)
    win.userContentController_didReceiveScriptMessage_(None, type("M", (), {"body": lambda self: "move"})())
    assert asked == [None]


class Now:
    """threading.Thread, run there and then."""

    def __init__(self, target, args=(), **kwargs):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def test_move_asks_then_what_quitting_asks_then_moves(mac, downloads, monkeypatch):
    win = window(mac, bundle=make_bundle(downloads))
    moved, asked = [], []
    monkeypatch.setattr(mac.module.threading, "Thread", Now)
    win.moveNow = lambda mover: moved.append(mover)
    win.askMove = lambda message, detail: asked.append(message) or False
    win.moveToApplications_(None)
    assert asked == ["Move Station Test to your Applications folder?"] and moved == []  # Not Now
    win.askMove = lambda message, detail: True
    win.beforeQuit = lambda proceed: proceed(False)  # Cancel when asked about quitting
    win.moveToApplications_(None)
    assert moved == [] and not win.moving
    del win.beforeQuit
    win.moveToApplications_(None)
    assert moved == [win.mover()] and win.moving
    win.moveToApplications_(None)  # once is enough
    assert len(moved) == 1


def test_moving_stops_the_app_and_reopens_it_from_applications(mac, downloads, tmp_path, monkeypatch):
    stopped = []
    win = window(mac, bundle=make_bundle(downloads), quit_server=lambda: stopped.append(1))
    mover = win.mover()
    events = []
    monkeypatch.setattr(mac.module.macmove, "quit_other_copies", lambda app: events.append("others"))
    mover.stage = lambda: events.append("stage")
    mover.swap = lambda: events.append("swap") or tmp_path / "Applications" / "Station Test.app"
    mover.reopen_after = lambda pid: events.append(("reopen", pid))
    mover.trash_original = lambda: events.append("trash")
    monkeypatch.setattr(win, "serverVersion", lambda: None)
    win.moveNow(mover)
    assert events == ["stage", "others", "swap", ("reopen", mac.module.os.getpid()), "trash"]
    assert stopped == [1] and win.stopped
    mac.AppHelper.callAfter.assert_called_with(mac.AppKit.NSApplication.sharedApplication().terminate_, None)


def test_a_failed_move_says_so_and_leaves_the_app_running(mac, downloads, monkeypatch):
    stopped = []
    win = window(mac, bundle=make_bundle(downloads), quit_server=lambda: stopped.append(1))
    mover = win.mover()
    win.moving = True
    quit_others = []
    monkeypatch.setattr(mac.module.macmove, "quit_other_copies", quit_others.append)

    def full():
        raise mac.module.macmove.MoveError("Couldn't copy Station Test into /Applications.")

    mover.stage = full
    win.moveNow(mover)
    func, app, message, detail = mac.AppHelper.callAfter.call_args.args
    assert func == mac.module.macmove.tell and message == "Couldn't move Station Test"
    assert detail.startswith("Couldn't copy Station Test into /Applications. You can quit Station Test")
    assert stopped == [] and not win.stopped and not win.moving
    assert quit_others == []  # the copy failed first: nothing else was quit


def test_the_pages_button_where_the_app_cant_tell_where_it_is_says_how(mac, monkeypatch):
    told = []
    monkeypatch.setattr(mac.module.macmove, "tell", lambda app, message, detail: told.append(detail))
    win = window(mac, bundle=mac.module.Path("/Applications/Station Test.app"))
    win.moveToApplications_(None)  # the page's button
    assert told == ["Quit Station Test, drag it into Applications and open it from there."]
    win.moveToApplications_(object())  # a menu (there's none in Applications): nothing
    assert len(told) == 1


def test_a_newer_one_in_applications_isnt_replaced_by_this_older_one(mac, downloads, tmp_path, monkeypatch):
    import plistlib
    newer = tmp_path / "Applications" / "Station Test.app"
    (newer / "Contents").mkdir(parents=True)
    with open(newer / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleShortVersionString": "1.3.0"}, f)
    monkeypatch.setattr(mac.module.macmove, "applications_folder", lambda home=None, override=None: tmp_path / "Applications")
    told, asked = [], []
    monkeypatch.setattr(mac.module.macmove, "tell", lambda app, message, detail: told.append(message))
    win = window(mac, bundle=make_bundle(downloads))
    win.askMove = lambda message, detail: asked.append(message) or True
    win.buildMenus()
    assert "Move to Applications…" not in titles(mac)
    win.moveToApplications_(None)  # the page's button
    assert told == ["A newer Station Test is in Applications"] and asked == []
    assert not win.moving
