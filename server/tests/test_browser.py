"""Station Server's page in a real browser (Chromium via Playwright), as
Station Player's is: a new server's first screen, adding and editing a
station through its form, going on air from the page and back off,
Settings and Help, the play log, light and dark, the new-version notice,
and every page checked with axe-core against WCAG 2.1 AA. Skipped when
Playwright isn't installed (CI installs it and sets
STATION_SERVER_REQUIRE_BROWSER, so a broken install fails instead)."""
from __future__ import annotations

import os
import shutil
import threading

import pytest

REQUIRED = os.environ.get("STATION_SERVER_REQUIRE_BROWSER") == "1"
if REQUIRED:
    import axe_playwright_python.sync_playwright as axe_api
    import playwright.sync_api as sync_api
else:
    sync_api = pytest.importorskip("playwright.sync_api")
    axe_api = pytest.importorskip("axe_playwright_python.sync_playwright")

from conftest import FFMPEG, station_export, write_wav  # noqa: E402
from station_server.config import ConfigStore  # noqa: E402
from station_server.desktop import Login  # noqa: E402
from station_server.onair import ServerApp  # noqa: E402
from station_server.web import make_server  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")

AXE = axe_api.Axe()
# WCAG 2.1 A and AA, as Station Studio's web tests check (web/e2e/a11y.ts).
WCAG_AA = {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]},
           "resultTypes": ["violations"]}


def accessibility_problems(page) -> list[str]:
    """What axe-core finds wrong on the page as it is now: each problem,
    where, and for contrast the colours. Any impact counts (Studio's gate
    takes serious and critical): there are none, and any new one is news."""
    found = []
    for v in AXE.run(page, options=WCAG_AA).response["violations"]:
        for node in v["nodes"]:
            colours = next((f" ({d['fgColor']} on {d['bgColor']}: {d['contrastRatio']}:1)"
                            for c in node.get("any", []) if isinstance(d := c.get("data"), dict)
                            and "contrastRatio" in d), "")
            found.append(f"{v['impact']} {v['id']}: {v['help']} at {node['target']}{colours}")
    return found


def themed(page, app, theme, ready="S.state"):
    """The page in light or dark, as Settings › General would set it."""
    app.config.appearance = theme
    page.reload()
    page.wait_for_function(f"() => ({ready}) && document.documentElement.dataset.theme === '{theme}'")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # no browser downloaded
            if REQUIRED:
                raise
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


@pytest.fixture
def exports(tmp_path):
    """A station-studio exports folder holding weeks 11 and 12."""
    files = [write_wav(tmp_path / "music" / f"{i}.wav", seconds=0.6, freq=300 + 100 * i) for i in range(3)]
    folder = tmp_path / "exports" / "rebirth-classics"
    folder.mkdir(parents=True)
    xml = station_export(tmp_path, files, titles=[("Artist", f"Track {i}") for i in range(3)])
    shutil.copy(xml, folder / "011.xml")
    shutil.copy(xml, folder / "012.xml")
    return folder


@pytest.fixture
def server(tmp_path):
    """Station Server on a free port, with nothing set up yet."""
    app = ServerApp(ConfigStore(tmp_path / "home"), ffmpeg=FFMPEG or "ffmpeg",
                    login=Login(platform="linux", home=tmp_path / "user"))
    httpd = make_server(app, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{httpd.server_address[1]}/"
    app.shutdown()
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def page(browser, server):
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    # Console errors too, but for a refused request, which a test may mean
    # to make (the page says why itself).
    pg.on("console", lambda m: errors.append(m.text)
          if m.type == "error" and not m.text.startswith("Failed to load resource") else None)
    pg.goto(server[1])
    pg.wait_for_function("() => S.state")
    yield pg
    ctx.close()
    assert not errors, errors


def nav(page, view):
    page.locator(f".sidebar .nav-item[data-view={view}]").click()


def a_station(app, exports, icecast=None, **more):
    """A station saved as the form would save it (on Icecast, when given)."""
    data = {"name": "Rebirth Classics", "playlist": str(exports), **more}
    if icecast is not None:
        data.update(server=f"icecast://127.0.0.1:{icecast.port}/classics", password="hackme")
    return app.save_station(data)


# ---------- a new server, and its first station ----------


def test_a_new_server_says_how_to_start_and_adds_a_station_from_its_form(page, server, exports, icecast):
    app, _ = server
    view = page.locator("#view")
    assert view.get_by_role("heading", name="Put a station on air").is_visible()
    view.get_by_role("button", name="Add a station").click()

    page.get_by_label("Name", exact=True).fill("Rebirth Classics")
    page.get_by_label("Playlist or folder of weekly exports").fill(str(exports))
    page.locator("#tab-server").click()
    page.get_by_label("Type").first.select_option("icecast")
    page.get_by_label("Address").first.fill("127.0.0.1")
    page.get_by_label("Port", exact=True).first.fill(str(icecast.port))
    page.get_by_label("Mount").first.fill("/classics")
    page.get_by_label("Source password").first.fill("hackme")
    page.get_by_role("button", name="Save", exact=True).click()

    # Saved: its page, in the sidebar, saying where its weeks come from.
    page.locator("#toast", has_text="Saved").wait_for()
    assert page.locator("#nav-stations").get_by_text("Rebirth Classics").is_visible()
    view.get_by_text("Plays the weeks in").wait_for()
    assert view.get_by_text("Week 12 now").is_visible()
    assert view.get_by_role("button", name="Go on air").is_visible()
    st = app.config.stations[0]
    assert st.name == "Rebirth Classics" and st.playlist == str(exports)
    assert st.server == f"icecast://127.0.0.1:{icecast.port}/classics" and st.password == "hackme"


def test_editing_a_station_keeps_what_isnt_changed(page, server, exports, icecast):
    app, _ = server
    sid = a_station(app, exports, icecast).id
    page.reload()
    page.wait_for_function("() => S.state && S.view.type === 'station'")
    page.locator("#view").get_by_role("button", name="Edit").click()
    page.get_by_label("Name", exact=True).fill("Rebirth Classics 2")
    page.get_by_role("button", name="Save", exact=True).click()

    page.locator("#toast", has_text="Saved").wait_for()
    assert page.locator("#nav-stations").get_by_text("Rebirth Classics 2").is_visible()
    st = app.config.station(sid)
    assert st.name == "Rebirth Classics 2"
    assert st.password == "hackme"  # its field said "unchanged" and was left alone
    assert st.server == f"icecast://127.0.0.1:{icecast.port}/classics" and st.playlist == str(exports)


@needs_ffmpeg
def test_on_air_from_the_page_and_back_off(page, server, exports, icecast, monkeypatch):
    import station_player.playlog
    monkeypatch.setattr(station_player.playlog, "MIN_SECONDS", 0)  # the test tracks are short
    app, _ = server
    sid = a_station(app, exports, icecast, start_mode="top").id
    page.reload()
    page.wait_for_function("() => S.state && S.view.type === 'station'")
    view = page.locator("#view")
    view.get_by_role("button", name="Go on air").click()

    # On the server: the music and its titles.
    assert icecast.got_audio.wait(15) and icecast.got_title.wait(15)
    assert icecast.titles[0] == "Artist - Track 0"
    # On the page: on air, with what's playing (the page asks every 2 seconds).
    view.get_by_role("button", name="Take off air").wait_for(timeout=10000)
    page.locator("#nav-stations .dot.on[aria-label='On air']").wait_for()  # its dot, said to a screen reader
    page.wait_for_function("() => /Track \\d/.test(document.querySelector('#view .panel.now')?.textContent || '')",
                           timeout=10000)
    # On air, in light and dark: the ON AIR pill, the playing row of the running order.
    for theme in ("light", "dark"):
        themed(page, app, theme, "S.state && S.state.stations[0].state === 'on'")
        view.locator(".panel.now").wait_for()
        assert accessibility_problems(page) == [], theme

    view.get_by_role("button", name="Take off air").click()
    view.get_by_role("button", name="Go on air").wait_for(timeout=10000)
    assert app.runners[sid].state == "off" and not app.config.station(sid).on_air


# ---------- Station Server's own pages ----------


def test_settings_open_on_general_and_every_page_draws(page):
    nav(page, "settings")
    general = page.locator("#tab-general")
    assert general.get_attribute("aria-selected") == "true"
    tabs = page.locator(".tabs[aria-label='Settings pages'] [role=tab]")
    ids = [tabs.nth(i).get_attribute("id") for i in range(tabs.count())]
    assert ids[0] == "tab-general" and ids[-1] == "tab-backup"
    for tab_id in ids:
        page.locator(f"#{tab_id}").click()
        assert page.locator(f"#{tab_id}").get_attribute("aria-selected") == "true"
        assert page.locator("#tab-page").inner_text().strip(), tab_id
    # The arrow keys move along the tabs, as a tab list's do.
    page.locator("#tab-general").click()
    page.keyboard.press("ArrowRight")
    assert page.locator("#tab-studio").get_attribute("aria-selected") == "true"
    assert page.evaluate("document.activeElement.id") == "tab-studio"


def test_help_pages_all_draw_and_whats_new_has_this_release(page):
    nav(page, "help")
    tabs = page.locator(".tabs[aria-label='Help pages'] [role=tab]")
    ids = [tabs.nth(i).get_attribute("id") for i in range(tabs.count())]
    assert ids[0] == "tab-start"
    for tab_id in ids:
        page.locator(f"#{tab_id}").click()
        assert page.locator("#tab-page").inner_text().strip(), tab_id
    page.locator("#tab-new").click()
    version = page.evaluate("S.state.version")
    page.locator("#tab-page").get_by_text(version).first.wait_for()


def test_the_play_log_draws_for_a_station(page, server, exports):
    app, _ = server
    a_station(app, exports)
    page.reload()
    page.wait_for_function("() => S.state && S.state.stations.length")
    nav(page, "log")
    view = page.locator("#view")
    view.get_by_role("heading").first.wait_for()
    assert "Play log" in view.inner_text()


def test_dark_by_default_and_light_is_kept(page, server):
    app, url = server
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    nav(page, "settings")
    page.locator("#appearance").select_option("light")
    page.wait_for_function("() => document.documentElement.dataset.theme === 'light'")
    page.wait_for_function("() => S.state.appearance === 'light'")
    assert app.config.appearance == "light"
    page.reload()
    page.wait_for_function("() => S.state")
    assert page.evaluate("document.documentElement.dataset.theme") == "light"


def test_a_new_version_is_said_in_the_sidebar_until_not_now(page, server):
    app, _ = server
    app.latest = "99.0.0"  # as if the update check had found it
    note = page.locator("#update")
    note.get_by_text("Station Server 99.0.0 is out.").wait_for(timeout=5000)
    # From pip, not the downloaded app: a link to the release, not Update now.
    assert note.get_by_role("link", name="Download it").is_visible()
    note.get_by_role("button", name="Not now").click()
    assert note.is_hidden()
    page.reload()
    page.wait_for_function("() => S.state")
    page.wait_for_timeout(2500)  # a poll or so
    assert note.is_hidden()  # remembered for that version


# ---------- the form says what's wrong, where it is ----------


def test_a_value_that_cant_be_saved_is_said_on_its_own_tab(page, server):
    app, _ = server
    page.locator("#view").get_by_role("button", name="Add a station").click()
    page.get_by_label("Name", exact=True).fill("Rebirth Classics")
    page.locator("#tab-live").click()
    page.get_by_label("Let presenters go live from their own encoder (BUTT, Mixxx, Winamp)").check()
    page.get_by_label("Port", exact=True).fill("80")  # below 1024
    page.locator("#tab-station").click()
    page.get_by_role("button", name="Save", exact=True).click()

    # Back on Live shows, where the port is, saying why; nothing saved.
    page.wait_for_function("() => document.querySelector('#tab-live')?.getAttribute('aria-selected') === 'true'")
    assert "The live shows port is between 1024 and 65534" in page.locator("#form-msg").inner_text()
    assert app.config.stations == []
    # Put right, it saves.
    page.get_by_label("Port", exact=True).fill("8010")
    page.get_by_role("button", name="Save", exact=True).click()
    # The next thing missing, said in the same place: a password for presenters.
    page.locator("#form-msg", has_text="Set a password for presenters going live").wait_for()
    page.get_by_label("Shared password (optional)").fill("letmein")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator("#toast", has_text="Saved").wait_for()
    assert app.config.stations[0].live_port == 8010


# ---------- from a phone, and from the Dock ----------


def test_from_a_phone_it_only_watches_listens_and_goes_on_and_off_air(page, server, exports):
    """Phone access (Settings › Phone access) is served by its own server,
    which says remote_view: the page then shows no editing or Settings."""
    app, url = server
    a_station(app, exports)

    def as_a_phone(route):
        resp = route.fetch()
        route.fulfill(response=resp, json={**resp.json(), "remote_view": True})

    page.route("**/api/state", as_a_phone)
    page.reload()
    page.wait_for_function("() => S.state && S.state.remote_view && S.view.type === 'station'")
    view = page.locator("#view")
    assert view.get_by_role("button", name="Go on air").is_visible()
    assert view.get_by_role("button", name="Edit").count() == 0
    sidebar = page.locator(".sidebar")
    for hidden in ("[data-view=new]", "[data-view=settings]", "#btn-quit"):
        assert sidebar.locator(hidden).is_hidden(), hidden
    assert sidebar.locator("[data-view=help]").is_visible()
    assert accessibility_problems(page) == []


def test_the_dock_menus_add_a_station_opens_the_form(page, server):
    app, url = server
    page.goto(url + "?view=new")
    page.wait_for_function("() => S.view.type === 'new'")
    assert page.get_by_label("Name", exact=True).is_visible()
    assert page.evaluate("location.search") == ""  # put back to /, so a reload doesn't open it again


# ---------- every page, checked by axe-core ----------


def test_every_page_passes_the_accessibility_checks_in_light_and_dark(page, server, exports, icecast):
    """axe-core against WCAG 2.1 AA (contrast, names, labels, roles…) on
    every page and tab, in both themes: a new server, a station's page and
    its Edit form, Settings, Help and the play log."""
    app, _ = server
    problems = {}

    def check(where):
        if found := accessibility_problems(page):
            problems[where] = found

    def tabs(label, where):
        bar = page.locator(f".tabs[aria-label='{label}'] [role=tab]")
        for tab_id in [bar.nth(i).get_attribute("id") for i in range(bar.count())]:
            page.locator(f"#{tab_id}").click()
            check(f"{where} › {tab_id[4:]}")

    for theme in ("light", "dark"):
        themed(page, app, theme)
        check(f"{theme}: a new server")
        page.locator("#view").get_by_role("button", name="Add a station").click()
        tabs("Station settings", f"{theme}: Add a station")
        nav(page, "settings")
        tabs("Settings pages", f"{theme}: Settings")
        nav(page, "help")
        tabs("Help pages", f"{theme}: Help")
        nav(page, "log")
        check(f"{theme}: Play log")
    a_station(app, exports, icecast, live=True, live_password="letmein")
    for theme in ("light", "dark"):
        themed(page, app, theme, "S.state && S.view.type === 'station'")
        check(f"{theme}: a station")
        page.locator("#view").get_by_role("button", name="Edit").click()
        tabs("Station settings", f"{theme}: Edit")
    assert problems == {}


def test_a_server_port_that_cant_be_used_is_said_on_the_server_tab(page, server):
    """As #216 checks it in clean_station: here on the page, saved from the
    Station tab."""
    app, _ = server
    page.locator("#view").get_by_role("button", name="Add a station").click()
    page.get_by_label("Name", exact=True).fill("Rebirth Classics")
    page.locator("#tab-server").click()
    page.get_by_label("Type").first.select_option("shoutcast")
    page.get_by_label("Address").first.fill("radio.example.com")
    page.get_by_label("Port", exact=True).first.fill("99999")
    page.get_by_label("Source password").first.fill("hackme")
    page.locator("#tab-station").click()
    page.get_by_role("button", name="Save", exact=True).click()
    page.wait_for_function("() => document.querySelector('#tab-server')?.getAttribute('aria-selected') === 'true'")
    assert "The server's port is a number from 1 to 65534" in page.locator("#form-msg").inner_text()
    assert app.config.stations == []
