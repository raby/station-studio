"""The player page in a real browser (Chromium via Playwright): gapless
playback, the queue, resuming, library search, volume levelling, the
new-version notice, and every page checked with axe-core against WCAG 2.1
AA. Skipped when Playwright isn't installed."""
import json
import math
import re
import os
import struct
import subprocess
import threading
import urllib.request
import time
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

# CI sets this so a broken browser install fails instead of skipping.
REQUIRED = os.environ.get("STATION_PLAYER_REQUIRE_BROWSER") == "1"
if REQUIRED:
    import axe_playwright_python.sync_playwright as axe_api
    import playwright.sync_api as sync_api
else:
    sync_api = pytest.importorskip("playwright.sync_api")
    axe_api = pytest.importorskip("axe_playwright_python.sync_playwright")

from station_player.config import ConfigStore  # noqa: E402
from station_player.directory import Directory  # noqa: E402
from station_player.server import PlayerApp, make_server  # noqa: E402

RATE = 22050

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


def offline(url, user_agent, limit):
    raise OSError("no internet in tests")


def tone(path: Path, seconds: float, amplitude: float, freq: float = 440.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(RATE * seconds)
    frames = b"".join(
        struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return path


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as exc:  # no browser downloaded
            if REQUIRED:
                raise
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


@pytest.fixture
def player(tmp_path):
    music = tmp_path / "Music"
    tone(music / "01 One.wav", 1.5, 0.5, 440)
    tone(music / "02 Two.wav", 3.0, 0.5, 550)
    tone(music / "03 Three.wav", 1.5, 0.5, 660)
    tone(music / "04 Quiet.wav", 2.0, 0.05, 330)
    store = ConfigStore(tmp_path / "home")
    store.config.studio = True  # everything shows (a new install without station-studio is the plain player)
    store.config.music_folders = [str(music)]
    store.config.stations = [{"name": "Test FM", "url": "http://127.0.0.1:9/stream"}]
    app = PlayerApp(store)
    app.directory = Directory(fetch=offline)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{server.server_address[1]}/", tmp_path
    server.shutdown()
    server.server_close()


def open_settings(page, tab):
    page.locator(".nav-item[data-view=settings]").click()
    page.locator(f"#tab-{tab}").click()


@pytest.fixture
def page(browser, player):
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(player[1])
    pg.wait_for_function("() => S.view.type === 'radio'")  # a new window opens on the Radio page
    pg.locator("#nav-folders .nav-item").first.click()
    pg.wait_for_selector("#view tbody tr")
    yield pg
    ctx.close()
    assert not errors, errors


def now_title(page) -> str:
    return page.locator("#now-title").inner_text()


def test_tracks_play_back_to_back_without_a_gap(page):
    page.evaluate("""() => {
      window.events = [];
      for (const d of decks) for (const type of ["playing", "ended"]) {
        d.addEventListener(type, () => window.events.push([type, d.dataset.trackId || "", performance.now()]));
      }
    }""")
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => events.filter(e => e[0] === 'ended').length >= 2", timeout=15000)
    events = page.evaluate("events")
    playing = [e for e in events if e[0] == "playing"]
    ended = [e for e in events if e[0] == "ended"]
    assert len({e[1] for e in playing}) >= 3
    # The next track was already playing when the last one ended.
    for end in ended[:2]:
        nxt = next(e for e in playing if e[1] != end[1] and e[2] > end[2] - 500)
        assert nxt[2] - end[2] < 30, events
    assert page.evaluate("S.order.length") == 4


def test_play_next_and_add_to_queue(page):
    rows = page.locator("#view tbody tr")
    rows.nth(0).dblclick()
    page.wait_for_function("() => !decks[deckIdx].paused")
    rows.nth(3).focus()
    page.keyboard.press("q")
    rows.nth(2).focus()
    page.keyboard.press("n")
    assert page.evaluate("S.upNext.map(t => t.name)") == ["Three", "Quiet"]
    assert page.locator("#upnext-count").inner_text() == "2"
    page.locator(".nav-item[data-view=upnext]").click()
    assert "Three" in page.locator("#view").inner_text()
    # Queued tracks play next, then the playlist carries on after "One".
    page.wait_for_function("() => current() && current().name === 'Three'", timeout=10000)
    page.wait_for_function("() => current() && current().name === 'Quiet'", timeout=10000)
    page.wait_for_function("() => current() && current().name === 'Two'", timeout=10000)
    assert page.evaluate("S.upNext.length") == 0


def test_track_menu_from_the_more_button(page):
    row = page.locator("#view tbody tr").nth(1)
    row.hover()
    row.locator(".row-more").click()
    menu = page.locator("#track-menu")
    assert menu.is_visible()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")  # "Add to queue"
    assert menu.is_hidden()
    # Nothing was playing, so the queued track starts.
    page.wait_for_function("() => current() && current().name === 'Two' && S.extra")


def test_resumes_where_it_left_off(page):
    page.locator("#view tbody tr").nth(1).dblclick()
    page.wait_for_function("() => decks[deckIdx].currentTime > 0.6")
    page.evaluate("audio.pause()")
    at = page.evaluate("audio.currentTime")
    page.reload()
    page.wait_for_function("() => current() && current().name === 'Two'")
    page.wait_for_function("() => audio.readyState >= 1 && audio.currentTime > 0")
    assert page.evaluate("audio.paused")
    assert abs(page.evaluate("audio.currentTime") - at) < 0.15
    assert now_title(page) == "Two"
    page.locator("#btn-play").click()
    page.wait_for_function("() => current().name === 'Three'", timeout=10000)


def test_resume_drops_tracks_that_left_the_library(page, player):
    app, _, tmp = player
    page.locator("#view tbody tr").nth(2).dblclick()
    page.wait_for_function("() => current() && current().name === 'Three'")
    page.evaluate("audio.pause()")
    (tmp / "Music" / "02 Two.wav").unlink()
    app.rescan()
    page.reload()
    page.wait_for_function("() => current() && current().name === 'Three'")
    assert page.evaluate("S.queue.map(t => t.name)") == ["One", "Three", "Quiet"]
    assert page.evaluate("S.queue[S.order[S.pos]].name") == "Three"


def test_resume_a_radio_station(page):
    page.locator(".nav-item[data-view=radio]").click()
    page.evaluate("playStation(S.lib.stations[0], { autoplay: false })")
    page.reload()
    page.wait_for_function("() => S.mode === 'radio'")
    assert "Test FM" in now_title(page)
    assert page.evaluate("radioEl.paused")


@pytest.fixture
def tone_station(tmp_path):
    """A "station" on this computer: a tone the player's relay can play."""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    tone(tmp_path / "streams" / "tone.wav", 20.0, 0.4)
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=str(tmp_path / "streams")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/tone.wav"
    server.shutdown()
    server.server_close()


def test_tuner_tunes_between_stations_and_the_wave_moves(page, player, tone_station):
    app = player[0]
    app.store.config.stations = [{"name": n, "url": f"{tone_station}?{i}"} for i, n in enumerate(["One FM", "Two FM", "Three FM"])]
    page.evaluate("loadState()")
    page.locator(".nav-item[data-view=radio]").click()
    tuner = page.get_by_role("slider", name="Tuner")
    sync_api.expect(tuner).to_have_attribute("aria-valuetext", "Not tuned")
    sync_api.expect(page.locator("#tuner-needle")).to_be_hidden()
    # (The page-wide accessibility check's station is one, too few for a tuner: so here.)
    assert not accessibility_problems(page)
    page.locator(".tuner-name", has_text="Two FM").click()
    page.wait_for_function("() => S.mode === 'radio' && !audio.paused && audio === radioRelay", timeout=10000)
    sync_api.expect(tuner).to_have_attribute("aria-valuetext", "Two FM")
    sync_api.expect(page.locator(".tuner-name.on")).to_have_text("Two FM")
    # The wave listens to the relay and moves with the sound.
    sync_api.expect(page.locator("#wave")).to_be_visible()
    page.wait_for_function("() => { const an = waveSource(); if (!an) return false; an.getFloatTimeDomainData(WAVE.buf);"
                           " return WAVE.buf.some((v) => Math.abs(v) > 0.05); }", timeout=10000)
    # Keys tune to the next station along.
    tuner.focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => S.station.name === 'Three FM'")
    sync_api.expect(tuner).to_have_attribute("aria-valuetext", "Three FM")
    page.keyboard.press("Home")
    page.wait_for_function("() => S.station.name === 'One FM'")
    # The scale numbers the stations, each under its own spot, and the
    # number keys tune to them like a car radio's presets.
    marks = page.locator("#tuner .tuner-mark")
    sync_api.expect(marks).to_have_text(["1", "2", "3"])
    for mark, line in zip(marks.all(), page.locator("#tuner .tuner-line").all()):
        m, ln = mark.bounding_box(), line.bounding_box()
        assert abs((m["x"] + m["width"] / 2) - (ln["x"] + ln["width"] / 2)) < 3
    page.keyboard.press("3")
    page.wait_for_function("() => S.station.name === 'Three FM'")
    sync_api.expect(marks.nth(2)).to_have_class(re.compile(r"\bon\b"))
    page.locator(".nav-item[data-view=radio]").focus()  # from anywhere on the page, not just the dial
    page.keyboard.press("2")
    page.wait_for_function("() => S.station.name === 'Two FM'")
    page.keyboard.press("7")  # no seventh station: nothing changes
    page.keyboard.press("Control+1")  # left for the browser
    page.wait_for_timeout(300)
    assert page.evaluate("S.station.name") == "Two FM"
    # Not while Ambient fills the screen over the dial.
    page.locator("#btn-ambient").click()
    sync_api.expect(page.locator("#ambient")).to_be_visible()
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    assert page.evaluate("S.station.name") == "Two FM"
    page.keyboard.press("Escape")
    sync_api.expect(page.locator("#ambient")).to_be_hidden()
    # Typing a number in a box types it, and tunes nothing.
    box_ = page.get_by_placeholder("Station name")
    box_.press("1")
    sync_api.expect(box_).to_have_value("1")
    assert page.evaluate("S.station.name") == "Two FM"
    box_.fill("")
    tuner.scroll_into_view_if_needed()  # the box is further down the page
    # Dragging the needle hisses between stations, and lets go on the nearest.
    box = tuner.bounding_box()
    y = box["y"] + box["height"] * 0.5  # on the scale, between the names
    page.mouse.move(box["x"] + box["width"] * 0.2, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=5)
    page.mouse.move(box["x"] + box["width"] * 0.62, y, steps=5)
    assert page.evaluate("TUNE.noise !== null && TUNE.noise.hum.length === 3")  # static over a hum
    page.mouse.up()
    page.wait_for_function("() => S.station.name === 'Two FM' && TUNE.noise === null")
    # Paused, the wave lies flat.
    page.evaluate("pauseAll()")
    page.wait_for_function("() => waveSource() === null")
    # Names take turns above and below the scale, each with its logo and a line to its spot.
    sync_api.expect(page.locator("#tuner .tuner-line")).to_have_count(3)
    sync_api.expect(page.locator("#tuner .tuner-name .glyph, #tuner .tuner-name .station-art")).to_have_count(3)
    scale = page.locator(".tuner-scale").bounding_box()
    above, below, again = (n.bounding_box() for n in page.locator(".tuner-name").all())
    assert above["y"] + above["height"] <= scale["y"] and below["y"] >= scale["y"] + scale["height"]
    assert again["y"] + again["height"] <= scale["y"]
    sync_api.expect(tuner).not_to_have_class(re.compile("logos-only"))
    # Crowded, only the logos show, with the names to hover over.
    app.store.config.stations = [{"name": f"A long station name {i}", "url": f"{tone_station}?{i}"} for i in range(14)]
    page.evaluate("loadState()")
    page.locator(".nav-item[data-view=home]").click()
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(page.locator("#tuner")).to_have_class(re.compile("logos-only"))
    sync_api.expect(page.locator(".tuner-name").first.locator(".tuner-label")).to_be_hidden()
    sync_api.expect(page.get_by_role("button", name="A long station name 3", exact=True)).to_have_count(1)


def test_ambient_mode(page):
    page.locator("#btn-ambient").click()
    box = page.locator("#ambient")
    sync_api.expect(box).to_be_visible()
    for key in ["fish", "waves", "rain", "stream", "night", "fire", "birds"]:
        page.locator(f'#ambient .seg[data-scene="{key}"]').click()
        sync_api.expect(page.locator(f'#ambient .seg[data-scene="{key}"]')).to_have_attribute("aria-pressed", "true")
        page.wait_for_function("() => AMB.sound && AMB.ctx.state === 'running'")
        page.wait_for_timeout(300)  # a few frames drawn (a drawing error fails the test)
        # Each scene swaps its made-up sound for its recording once loaded.
        page.wait_for_function("() => AMB.sound.real", timeout=15000)
    assert page.evaluate("store('ambient-scene')") == "birds"
    # Its volume, and the sleep timer's fade, set the level.
    page.locator("#ambient input[type=range]").fill("0.2")
    assert page.evaluate("AMB.volume") == 0.2
    page.evaluate("volMul.sleep = 0.5; applyVolume()")
    page.wait_for_function("() => Math.abs(AMB.out.gain.value - 0.05) < 0.01")
    page.evaluate("volMul.sleep = 1; applyVolume()")
    # The controls fade after a few still seconds, and come back on a move.
    page.wait_for_function("() => $('#ambient').classList.contains('still')", timeout=6000)
    page.mouse.move(200, 200)
    sync_api.expect(box).not_to_have_class(re.compile("still"))
    page.keyboard.press("Escape")
    sync_api.expect(box).to_be_hidden()
    assert page.evaluate("AMB.sound") is None
    sync_api.expect(page.locator("#btn-ambient")).to_be_focused()
    # Opened again it starts the last scene; the sleep timer's end stops its sound.
    page.locator("#btn-ambient").click()
    sync_api.expect(page.locator('#ambient .seg[aria-pressed="true"]')).to_have_text("Birds")
    page.evaluate("setSleep(0.001)")
    page.wait_for_function("() => AMB.sound === null", timeout=5000)
    page.locator("#btn-ambient-close").click()


def test_the_fire_smoulders_rather_than_flickers(page):
    """Plan item 9 (F4): half the speed and half the swing of the first fire,
    which is still there at FIRE_LIVELY = 1."""
    got = page.evaluate("""() => {
      const glow = [], reach = [], first = [], firstReach = [];
      // The first fire's own sums, as they were written before.
      const before = (t) => 0.85 + 0.15 * Math.sin(t * 7) * Math.sin(t * 3.1);
      const beforeReach = (t, i) => 0.7 + 0.3 * Math.sin(t * (4 + i * 0.7) + i * 1.7) * Math.sin(t * 2.3 + i);
      let same = true, dips = 0, firstDips = 0, prev = 1, prevFirst = 1, falling = false, fallingFirst = false;
      for (let t = 0; t < 60; t += 0.005) {
        const g = fireGlow(t), g1 = fireGlow(t, 1);
        glow.push(g); first.push(g1);
        for (let i = 0; i < 9; i++) { reach.push(flameReach(t, i)); firstReach.push(flameReach(t, i, 1)); }
        same = same && Math.abs(g1 - before(t)) < 1e-9 && Math.abs(flameReach(t, 4, 1) - beforeReach(t, 4)) < 1e-9;
        // Count the glow's dips: a fall that turns into a rise.
        if (g > prev) { if (falling) dips++; falling = false; } else if (g < prev) falling = true;
        if (g1 > prevFirst) { if (fallingFirst) firstDips++; fallingFirst = false; } else if (g1 < prevFirst) fallingFirst = true;
        prev = g; prevFirst = g1;
      }
      return { lively: FIRE_LIVELY, glow: [Math.min(...glow), Math.max(...glow)], reach: [Math.min(...reach), Math.max(...reach)],
               first: [Math.min(...first), Math.max(...first)], firstReach: [Math.min(...firstReach), Math.max(...firstReach)],
               same, dips, firstDips };
    }""")
    assert got["lively"] == 0.5
    assert got["same"]  # at 1, exactly the first fire
    assert got["first"][0] == pytest.approx(0.70, abs=0.01) and got["firstReach"][0] == pytest.approx(0.40, abs=0.01)
    assert got["glow"][0] == pytest.approx(0.85, abs=0.01) and got["glow"][1] <= 1
    assert got["reach"][0] == pytest.approx(0.70, abs=0.01) and got["reach"][1] <= 1
    assert got["dips"] == pytest.approx(got["firstDips"] / 2, rel=0.15)  # half as often


def test_ambient_shooting_stars_and_easter_eggs(page):
    """Now and then: the odd shooting star at night, and in each scene a
    rarer Easter egg. Each scene's frame is drawn twice at the same moment,
    with and without its egg, so nothing else moves between them."""
    lengths = {"waves": 2.6, "rain": 16, "stream": 24, "birds": 45, "night": 8, "fire": 18, "fish": 20}
    for scene, length in lengths.items():
        changed = page.evaluate("""([scene, length]) => {
          const draw = { fish: drawFish, waves: drawSea, birds: drawDawn, rain: drawRain, fire: drawFire,
            night: drawNight, stream: drawStream }[scene];
          const cv = document.createElement("canvas");
          cv.width = 600; cv.height = 400;
          const g = cv.getContext("2d");
          const t = 1000, later = { at: 1e9, seed: 0.37 };
          const frame = (moments) => {
            AMB.moments = moments;
            AMB.last = t;  // no time passes between frames: nothing moves
            draw(g, 600, 400, t, 1);
            return g.getImageData(0, 0, 600, 400).data;
          };
          AMB.things = [];
          frame({ egg: { ...later }, star: { ...later } });
          const plain = frame({ egg: { ...later }, star: { ...later } });
          const egg = frame({ egg: { at: t - length / 2, seed: 0.37 }, star: { ...later } });
          let n = 0;
          for (let i = 0; i < plain.length; i += 4) if (Math.abs(plain[i] - egg[i]) + Math.abs(plain[i + 1] - egg[i + 1]) > 24) n++;
          return n;
        }""", [scene, length])
        assert changed > 60, (scene, changed)
    # The shooting star, at night.
    star = page.evaluate("""() => {
      const cv = document.createElement("canvas");
      cv.width = 600; cv.height = 400;
      const g = cv.getContext("2d");
      const t = 500, later = { at: 1e9, seed: 0.2 };
      const frame = (star) => { AMB.moments = { egg: { ...later }, star }; AMB.last = t; drawNight(g, 600, 400, t, 1);
        return g.getImageData(0, 0, 600, 400).data; };
      AMB.things = [];
      frame({ ...later });
      const plain = frame({ ...later }), shot = frame({ at: t - 0.5, seed: 0.2 });
      let n = 0;
      for (let i = 0; i < plain.length; i += 4) if (plain[i] !== shot[i]) n++;
      return n;
    }""")
    assert star > 20
    # The dolphin starts and ends out of sight, under the wave it leaps
    # from (whichever way it goes), and the heart leaves the window's
    # line style as it found it.
    got = page.evaluate("""() => {
      const cv = document.createElement("canvas");
      cv.width = 900; cv.height = 600;
      const g = cv.getContext("2d");
      const t = 700, later = { at: 1e9, seed: 0.5 };
      const frame = (egg) => { AMB.moments = { egg }; AMB.last = t; drawSea(g, 900, 600, t, 1);
        return g.getImageData(0, 0, 900, 600).data; };
      const differs = (a, b) => { let n = 0; for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) > 24) n++; return n; };
      const plain = frame({ ...later });
      const ends = [0.37, 0.81].flatMap((seed) => [0.001, 0.999].map((q) => differs(plain, frame({ at: t - 2.6 * q, seed }))));
      AMB.things = [];
      g.lineJoin = "miter";
      AMB.moments = { egg: { at: t - 8, seed: 0.5 } };
      AMB.last = t;
      drawRain(g, 900, 600, t, 1);
      return { ends, join: g.lineJoin };
    }""")
    assert got["ends"] == [0, 0, 0, 0] and got["join"] == "miter"
    # When: an egg not in a scene's first minute and a half (nor ever in
    # the still frame shown for reduced motion, which is always t = 0),
    # then 4 to 8 minutes after the last; a star every 15 to 45 seconds.
    got = page.evaluate("""() => {
      AMB.moments = {};
      const at0 = moment("egg", 0, { ...EGG, length: 10 });
      const first = AMB.moments.egg.at;
      const during = moment("egg", first + 5, { ...EGG, length: 10 });
      const after = moment("egg", first + 11, { ...EGG, length: 10 });
      const next = AMB.moments.egg.at - (first + 11);
      moment("star", 0, STAR);
      return { at0, first, during: during && during.p, after, next, star: AMB.moments.star.at };
    }""")
    assert got["at0"] is None and got["after"] is None
    assert 90 <= got["first"] <= 240 and abs(got["during"] - 0.5) < 1e-9
    assert 240 <= got["next"] <= 480
    assert 6 <= got["star"] <= 20


def test_ambient_trees_are_tiered_firs_not_spikes(page):
    """The Stream scene's woods and the Night scene's pines are firs with
    drooping tiers, not plain triangles that read as jagged mountains.
    Walking along the treeline against the sky, each tier's lower corner
    makes the edge step down sharply between one column and the next; a
    triangle's straight edges never do."""
    for scene in ("stream", "night"):
        for width, height in [(1200, 750), (600, 900), (2200, 700)]:
            steps = page.evaluate("""([scene, w, h]) => {
              // A tree pixel: the Stream's sky is pale (red above 180 below
              // its top fifth), its woods greener and darker; the Night's
              // pines and ridge are near black against the sky and far hills.
              const tree = scene === "stream" ? (r, gr) => r < 180 && gr > r : (r, gr, b) => r + gr + b < 45;
              const cv = document.createElement("canvas");
              cv.width = w; cv.height = h;
              const g = cv.getContext("2d");
              // One star off the canvas: no fireflies, nothing else drawn.
              AMB.things = [{ kind: "star", x: -9, y: -9, r: 0, speed: 0, phase: 0 }];
              AMB.moments = { egg: { at: 1e9, seed: 0.5 }, star: { at: 1e9, seed: 0.5 } };
              AMB.last = 50;
              ({ stream: drawStream, night: drawNight })[scene](g, w, h, 50, 1);
              const px = g.getImageData(0, 0, w, h).data;
              const line = [];
              for (let x = 0; x < w; x++) {
                let y = Math.round(h * 0.2);
                while (y < h - 1) { const i = (y * w + x) * 4; if (tree(px[i], px[i + 1], px[i + 2])) break; y++; }
                line.push(y);
              }
              let steps = 0;
              for (let x = 1; x < w; x++) if (Math.abs(line[x] - line[x - 1]) >= 6) steps++;
              return steps;
            }""", [scene, width, height])
            assert steps >= 12, (scene, width, height, steps)


def test_ambient_stream_woods_are_drawn_once_per_size_and_look_the_same(page):
    """The Stream's woods don't move: drawn once for the window's size and
    copied each frame (drawing their firs every frame was most of it), and
    the copy looks as drawing them straight onto the sky did."""
    got = page.evaluate("""() => {
      const pic = (w, h) => { const cv = document.createElement("canvas"); cv.width = w; cv.height = h; return cv; };
      AMB.things = []; AMB.moments = { egg: { at: 1e9, seed: 0.5 }, star: { at: 1e9, seed: 0.5 } }; AMB.woods = null;
      const a = pic(900, 600), g = a.getContext("2d");
      drawStream(g, 900, 600, 50, 1);
      const first = AMB.woods.canvas;
      drawStream(g, 900, 600, 51, 1);
      const same = AMB.woods.canvas === first;
      // As it was drawn before: the firs straight onto the sky, every frame.
      const b = pic(900, 600), h = b.getContext("2d");
      const sky = h.createLinearGradient(0, 0, 0, 600 * 0.6);
      sky.addColorStop(0, "#a9cdb8"); sky.addColorStop(1, "#e7dfb6");
      h.fillStyle = sky; h.fillRect(0, 0, 900, 600);
      const size = 600, more = Math.max(1, 900 / size / 1.6);
      for (const [color, lit, base, tall, count, seed] of [["#88ad95", "#9dbea6", 0.47, 0.15, 34, 1],
          ["#6f9a7f", "#84ad92", 0.53, 0.2, 26, 20], ["#3f6b52", "#52805f", 0.59, 0.27, 18, 50]]) {
        const n = Math.round(count * more);
        for (const [fill, lift] of [[lit, 0.035], [color, 0]]) {
          h.fillStyle = fill; h.fillRect(0, 600 * base, 900, 600 * 0.2);
          for (let i = 0; i < n; i++) {
            const x = (i + steady(i + seed) * 0.8) / n * 900, th = size * tall * (0.55 + steady(i + seed + 7) * 0.45);
            fir(h, x - th * lift, 600 * base + 2 - th * lift, th, 0.27);
          }
        }
      }
      // Compare the sky and woods (above the ground, which the scene draws next).
      const top = Math.floor(600 * 0.62), pa = g.getImageData(0, 0, 900, top).data, pb = h.getImageData(0, 0, 900, top).data;
      let worst = 0, differ = 0;
      for (let i = 0; i < pa.length; i++) {
        const d = Math.abs(pa[i] - pb[i]);
        worst = Math.max(worst, d);
        if (d > 1) differ++;
      }
      const share = differ / pa.length;
      drawStream(g, 1200, 600, 52, 1);
      const resized = AMB.woods.canvas !== first && AMB.woods.key === "1200x600";
      openAmbient();
      setAmbientScene("stream");
      drawStream(g, 1200, 600, 53, 1);
      setAmbientScene("waves");
      const droppedOnLeaving = AMB.woods === null;
      setAmbientScene("stream");
      drawStream(g, 1200, 600, 54, 1);
      closeAmbient();
      const droppedOnClosing = AMB.woods === null;
      return { same, worst, share, resized, droppedOnLeaving, droppedOnClosing };
    }""")
    assert got["same"] and got["resized"] and got["droppedOnLeaving"] and got["droppedOnClosing"], got
    # At most rounding (out of 255), and only where a fir's soft edge meets
    # the sky: blending it in two steps rounds a little differently.
    assert got["worst"] <= 4 and got["share"] < 0.02, got


def test_ambient_plays_a_recording_when_there_is_one(page, tmp_path):
    # A recording for Rain, as the app would ship it in static/ambient/.
    rec = tone(tmp_path / "rain.wav", 2.0, 0.3, 300).read_bytes()
    listing = {"rain": {"file": "rain.ogg", "title": "Rain on a roof", "by": "Someone", "licence": "CC0"}}
    page.route("**/ambient/sounds.json", lambda r: r.fulfill(json=listing))
    page.route("**/ambient/rain.ogg", lambda r: r.fulfill(body=rec, content_type="audio/ogg"))
    page.locator("#btn-ambient").click()
    page.locator('#ambient .seg[data-scene="rain"]').click()
    page.wait_for_function("() => AMB.sound && AMB.sound.real")
    sync_api.expect(page.locator("#ambient .ambient-credit")).to_have_text("Rain on a roof by Someone (CC0)")
    # Round it goes: a second time through is lined up before the first ends.
    page.wait_for_function("() => AMB.sound.parts.length >= 1")
    # A scene without one keeps its made-up sound, and loses the credit.
    page.route("**/ambient/fish.mp3", lambda r: r.fulfill(status=404))
    page.evaluate("delete AMB.buffers.fish")
    page.locator('#ambient .seg[data-scene="fish"]').click()
    page.wait_for_function("() => AMB.sound && AMB.ctx.state === 'running'")
    page.wait_for_timeout(300)
    assert page.evaluate("AMB.sound.real") is False
    sync_api.expect(page.locator("#ambient .ambient-credit")).to_be_hidden()
    page.locator("#btn-ambient-close").click()


def test_ambient_recordings_are_served(player):
    url = player[1] + "ambient/sounds.json"
    with urllib.request.urlopen(url) as r:
        assert r.headers["Content-Type"] == "application/json"
        listing = json.load(r)
    for info in listing.values():
        with urllib.request.urlopen(player[1] + "ambient/" + info["file"]) as r:
            assert r.headers["Content-Type"].startswith("audio/")


def test_mini_player_pops_out_and_back(page):
    # Chrome and Edge: the bar moves into a picture-in-picture window.
    page.evaluate("""() => {
        const ask = documentPictureInPicture.requestWindow.bind(documentPictureInPicture);
        documentPictureInPicture.requestWindow = (o) => { window.asked = o; return ask(o); };
    }""")
    btn = page.locator("#btn-mini")
    sync_api.expect(btn).to_have_attribute("aria-label", "Pop out the player")
    btn.click()
    page.wait_for_function("() => MINI.on && miniDoc && miniDoc.querySelector('.bar')")
    assert page.evaluate("document.querySelector('.bar')") is None
    page.wait_for_function("() => getComputedStyle(miniDoc.querySelector('.bar')).position === 'fixed'")
    # It asks for a small window: one row, with only previous, play and next.
    assert page.evaluate("asked") == {"width": 380, "height": 110, "preferInitialWindowPlacement": True}
    assert page.evaluate("miniDoc.querySelector('#btn-shuffle').offsetParent") is None
    # Bigger (as headless Chrome makes it), the bar scales up to fill it.
    page.wait_for_function("() => parseFloat(miniDoc.querySelector('.bar').style.zoom) > 1")
    # Its buttons still work, and what's playing shows there.
    page.evaluate("miniDoc.querySelector('#btn-play').click()")
    page.wait_for_function("() => !audio.paused")
    page.wait_for_function("() => miniDoc.querySelector('#now-title').textContent === 'One'")
    assert page.evaluate("miniDoc.querySelector('#btn-mini').getAttribute('aria-label')") == "Put the player back"
    page.evaluate("miniDoc.querySelector('#btn-mini').click()")
    page.wait_for_function("() => !MINI.on && document.querySelector('.app > .bar')")
    sync_api.expect(btn).to_have_attribute("aria-label", "Pop out the player")
    assert page.evaluate("$('.bar').style.zoom") == ""
    assert page.evaluate("!audio.paused")
    # Closing the little window puts it back too.
    btn.click()
    page.wait_for_function("() => MINI.on && miniDoc")
    page.evaluate("MINI.win.close()")
    page.wait_for_function("() => !MINI.on && document.querySelector('.app > .bar')")
    sync_api.expect(page.locator("#btn-play")).to_be_visible()
    page.bring_to_front()  # the little window had the focus; later tests need it back here


def test_mini_player_in_the_mac_app(browser, player):
    # As in the Mac app's own window, which hears what the page says.
    ctx = browser.new_context()
    ctx.add_init_script("""
        window.said = [];
        // (Appearance messages from theme.js have their own test.)
        window.webkit = { messageHandlers: { stationApp: { postMessage: (m) => {
          if (!String(m).startsWith("appearance:")) window.said.push(m);
        } } } };
    """)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(player[1])
    pg.wait_for_function("() => launch.ready")
    btn = pg.locator("#btn-mini")
    sync_api.expect(btn).to_have_attribute("aria-label", "Pop out the player")
    btn.click()
    assert pg.evaluate("said") == ["mini"]
    sync_api.expect(pg.locator("body")).to_have_class(re.compile("mini"))
    sync_api.expect(pg.locator(".sidebar")).to_be_hidden()
    sync_api.expect(pg.locator("#btn-play")).to_be_visible()
    sync_api.expect(btn).to_have_attribute("aria-label", "Put the player back")
    btn.click()
    assert pg.evaluate("said") == ["mini", "full"]
    sync_api.expect(pg.locator(".sidebar")).to_be_visible()
    # View › Mini Player in the menu bar, twice.
    pg.evaluate("stationApp.mini()")
    sync_api.expect(pg.locator("body")).to_have_class(re.compile("mini"))
    pg.evaluate("stationApp.mini()")
    assert pg.evaluate("said") == ["mini", "full", "mini", "full"]
    # The window putting itself back says so; the page needn't answer.
    pg.evaluate("stationApp.mini(true)")
    pg.evaluate("stationApp.mini(false)")
    assert pg.evaluate("said") == ["mini", "full", "mini", "full", "mini"]
    sync_api.expect(pg.locator(".sidebar")).to_be_visible()
    ctx.close()
    assert not errors, errors


def test_library_search(page):
    box = page.locator("#lib-search")
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement.id") == "lib-search"
    box.type("thr")
    page.wait_for_function("() => S.view.type === 'search'")
    page.wait_for_selector("#view h1:has-text('Search: thr')")
    assert page.locator("#view tbody tr").count() == 1
    box.press("Enter")
    page.wait_for_function("() => document.activeElement.matches('#view tbody tr')")
    page.keyboard.press("Enter")
    page.wait_for_function("() => current() && current().name === 'Three'")
    assert "Search" in page.locator("#now-sub").inner_text()
    box.fill("")
    box.press("Escape")
    page.wait_for_function("() => S.view.type !== 'search'")


def test_volume_levelling_measures_and_evens_out_tracks(page, player):
    app, _, tmp = player
    open_settings(page, "playback")
    page.locator("input[data-key=level]").check()
    page.locator("#nav-folders .nav-item").first.click()
    page.locator("#view tbody tr").nth(3).dblclick()  # the quiet one
    page.wait_for_function("() => L.known.has(current().id)", timeout=15000)
    quiet = page.evaluate("L.known.get(current().id)")
    page.locator("#view tbody tr").nth(0).dblclick()
    page.wait_for_function("() => L.known.has(current().id)", timeout=15000)
    loud = page.evaluate("L.known.get(current().id)")
    # A sine at amplitude A measures about 20*log10(A) - 3.7 LUFS (K-weighted).
    assert loud["lufs"] - quiet["lufs"] == pytest.approx(20, abs=1.5)
    assert loud["peak"] == pytest.approx(0.5, abs=0.02)
    gains = page.evaluate("[...L.known.keys()].map(id => levelGain(id))")
    assert max(gains) / min(gains) > 5
    assert page.evaluate("L.master !== null && decks.every(d => d.volume === 1)")
    # Measurements are remembered by the server for next time (each is
    # sent in the background, so the second may still be on its way).
    deadline = time.monotonic() + 5
    while True:
        saved = json.loads((tmp / "home" / "loudness.json").read_text())
        if len(saved["entries"]) >= 2 or time.monotonic() > deadline:
            break
        time.sleep(0.05)
    assert len(saved["entries"]) >= 2


def test_new_version_notice(page, player):
    app, url, _ = player
    app.latest_version = "99.0.0"
    page.reload()
    note = page.locator("#update")
    note.wait_for(state="visible")
    assert "99.0.0" in note.inner_text()
    sync_api.expect(note.get_by_role("button", name="Update now")).to_be_visible()
    note.get_by_role("button", name="Not now").click()
    assert note.is_hidden()
    page.reload()
    page.wait_for_selector("#view tbody tr")
    assert note.is_hidden()  # dismissed for this version


def test_a_new_version_found_while_the_window_is_open_shows_without_reopening(page, player):
    # The hourly check finds a release hours after the window opened: the
    # sidebar says so within a second or two, as Studio's and Server's do.
    app = player[0]
    app.store.config.check_updates = True
    note = page.locator("#update")
    sync_api.expect(note).to_be_hidden()
    notes = {"99.0.0": {"version": "99.0.0", "date": None, "intro": [],
                        "groups": [{"heading": "Added", "items": ["Something new."]}]}}
    app.check_for_update(fetch=lambda: ("99.0.0", notes)).join(5)
    sync_api.expect(note).to_contain_text("Station Player 99.0.0 is out", timeout=5000)
    sync_api.expect(note.get_by_role("button", name="Update now")).to_be_visible()
    # What it changes, folded under What's new until asked for.
    sync_api.expect(note.get_by_text("Something new.")).to_be_hidden()
    note.get_by_text("What's new").click()
    sync_api.expect(note.get_by_text("Something new.")).to_be_visible()


def test_update_from_settings(page, player, monkeypatch):
    import station_player.server as server_mod
    from station_player import updates
    from station_player.selfupdate import Updater

    app = player[0]
    monkeypatch.setattr(updates, "_fetch_latest", lambda: "99.0.0")
    runs = []

    def run(cmd, **kwargs):
        runs.append(cmd)
        if "pip" in cmd:
            return subprocess.CompletedProcess(cmd, run.code, "", "ERROR: no network")
        return subprocess.CompletedProcess(cmd, 0, "99.0.0\n", "")

    def launch(cmd):
        # What starting the new version looks like from the page.
        monkeypatch.setattr(server_mod, "__version__", "99.0.0")

    run.code = 1
    app.updater = Updater(lambda: None, kind="pip", run=run, launch=launch)
    open_settings(page, "general")
    box = page.locator("#update-settings")
    sync_api.expect(box).to_contain_text(f"You have Station Player {server_mod.__version__}")
    box.get_by_role("button", name="Check for updates").click()
    sync_api.expect(box).to_contain_text("Station Player 99.0.0 is out")
    note = page.locator("#update")
    sync_api.expect(note).to_contain_text("Station Player 99.0.0 is out")
    assert "null" not in note.inner_text()  # nothing stray in the sidebar note
    # It didn't work: say why, and where to get it instead.
    box.get_by_role("button", name="Update to 99.0.0").click()
    sync_api.expect(box.locator(".update-failed")).to_contain_text("no network")
    assert box.get_by_role("link", name="Download it yourself").get_attribute("href").endswith("/player-v99.0.0")
    # It works: the page reloads into the new version.
    run.code = 0
    page.evaluate("window.notReloaded = true")
    box.get_by_role("button", name="Update to 99.0.0").click()
    page.wait_for_function("() => !window.notReloaded && S.lib && S.lib.version === '99.0.0'", timeout=15000)
    assert runs[-2][-1] == "station-player==99.0.0"


def test_choose_the_stations_on_the_tuner(page, player):
    app = player[0]
    app.store.config.stations = [{"name": f"Station {i}", "url": f"http://127.0.0.1:9/{i}"} for i in range(4)]
    page.reload()

    def tick(name):
        return page.get_by_role("checkbox", name=name, exact=True)

    page.locator(".nav-item[data-view=radio]").click()
    dial = page.locator(".tuner")
    sync_api.expect(dial).to_contain_text("Station 1")
    open_settings(page, "radio")
    tick("Station 1").uncheck()
    sync_api.expect(tick("Station 1")).to_be_focused()
    assert app.store.config.stations[1]["tuner"] is False
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(dial).not_to_contain_text("Station 1")
    sync_api.expect(page.locator(".card", has_text="Station 1")).to_be_visible()  # its card stays
    # Fewer than two on it: no tuner at all.
    open_settings(page, "radio")
    tick("Station 2").uncheck()
    tick("Station 3").uncheck()
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(dial).to_have_count(0)
    open_settings(page, "radio")
    tick("Station 1").check()
    sync_api.expect(tick("Station 1")).to_be_focused()  # put back once it's saved
    for _ in range(50):  # the save may still be on its way
        if "tuner" not in app.store.config.stations[1]:
            break
        page.wait_for_timeout(100)
    assert "tuner" not in app.store.config.stations[1]
    # Saved settings keep it.
    from station_player.config import config_from_json
    assert config_from_json(app.store.config.to_json()).stations[2]["tuner"] is False


def tuner_names(page):
    return page.locator("#tuner .tuner-name").evaluate_all("(ns) => ns.map((n) => n.textContent)")


def tuner_sides(page):
    return page.locator("#tuner .tuner-name").evaluate_all("(ns) => ns.map((n) => n.classList.contains('low') ? 'below' : 'above')")


def drag(page, source, x, y):
    """Drag with the mouse from the middle of `source` to (x, y), in steps."""
    box = source.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(x, y, steps=8)
    page.mouse.up()


def test_dragging_a_name_along_the_dial_moves_its_station(page, player):
    app = player[0]
    app.store.config.stations = [{"name": n, "url": f"http://127.0.0.1:9/{n}", "tags": t}
                                 for n, t in (("Alpha", ["jazz"]), ("Bravo", ["talk"]), ("Charlie", ["jazz"]),
                                              ("Delta", ["jazz"]))]
    page.reload()
    page.locator(".nav-item[data-view=radio]").click()
    assert tuner_names(page) == ["Alpha", "Bravo", "Charlie", "Delta"]
    assert tuner_sides(page) == ["above", "below", "above", "below"]  # taking turns, as before
    dial = page.locator("#tuner").bounding_box()
    scale = page.locator(".tuner-scale").bounding_box()
    above = scale["y"] - 22
    # Alpha to the third spot, staying above: the marker shows where, and nothing tunes.
    alpha = page.locator(".tuner-name", has_text="Alpha")
    box = alpha.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(dial["x"] + dial["width"] * 0.6, above, steps=8)
    drop = page.locator("#tuner-drop")
    sync_api.expect(drop).to_be_visible()
    assert drop.evaluate("(d) => d.style.left") == "62.5%" and "low" not in (drop.get_attribute("class") or "")
    page.mouse.up()
    sync_api.expect(page.locator("#tuner .tuner-name").nth(2)).to_have_text("Alpha")
    assert [s["name"] for s in app.store.config.stations] == ["Bravo", "Charlie", "Alpha", "Delta"]
    assert "side" not in app.store.config.stations[2]  # above is where its turn puts it: still Automatic
    sync_api.expect(page.locator("#tuner-drop")).to_be_hidden()
    assert page.evaluate("S.mode") != "radio"  # a drag doesn't tune
    sync_api.expect(page.locator(".card").first).to_contain_text("Bravo")  # the cards follow
    # Delta across the scale: its name below → above, set as Above (its turn says below).
    delta = page.locator(".tuner-name", has_text="Delta")
    box = delta.bounding_box()
    drag(page, delta, box["x"] + box["width"] / 2, above)
    page.wait_for_function("() => S.lib.stations[3].side === 'above'")
    assert tuner_sides(page)[3] == "above"
    assert app.store.config.stations[3]["side"] == "above"
    # Shown by tag, the dial's the jazz stations: Delta to the front goes before Charlie in the list.
    page.locator("#station-tags .chip", has_text="jazz").click()
    assert tuner_names(page) == ["Charlie", "Alpha", "Delta"]
    dial = page.locator("#tuner").bounding_box()
    drag(page, page.locator(".tuner-name", has_text="Delta"), dial["x"] + dial["width"] * 0.1, above)
    page.wait_for_function("() => S.lib.stations.map((s) => s.name).join() === 'Bravo,Delta,Charlie,Alpha'")
    assert tuner_names(page) == ["Delta", "Charlie", "Alpha"]
    # A click still tunes.
    page.locator(".tuner-name", has_text="Charlie").click()
    page.wait_for_function("() => S.station && S.station.name === 'Charlie'")


def test_a_drag_on_the_dial_can_be_called_off(page, player):
    app = player[0]
    app.store.config.stations = [{"name": n, "url": f"http://127.0.0.1:9/{n}"} for n in ("Alpha", "Bravo", "Charlie")]
    page.reload()
    page.locator(".nav-item[data-view=radio]").click()
    dial = page.locator("#tuner").bounding_box()

    def start_dragging(name):
        box = page.locator(".tuner-name", has_text=name).bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(dial["x"] + dial["width"] * 0.85, box["y"] + box["height"] / 2, steps=6)
        sync_api.expect(page.locator("#tuner-drop")).to_be_visible()

    # Escape.
    start_dragging("Alpha")
    page.keyboard.press("Escape")
    sync_api.expect(page.locator("#tuner-drop")).to_be_hidden()
    page.mouse.up()
    # Let go well away from the dial: it fades as it goes, and the marker with it.
    start_dragging("Alpha")
    page.mouse.move(dial["x"] + dial["width"] * 0.85, dial["y"] + dial["height"] + 120, steps=6)
    sync_api.expect(page.locator(".tuner-name.moving.away")).to_have_count(1)
    sync_api.expect(page.locator("#tuner-drop")).to_be_hidden()
    page.mouse.up()
    # The page redrawn under it (a phone remote's request, say).
    start_dragging("Alpha")
    page.evaluate("renderView()")
    page.mouse.up()
    page.wait_for_timeout(300)
    assert tuner_names(page) == ["Alpha", "Bravo", "Charlie"]
    assert [s["name"] for s in app.store.config.stations] == ["Alpha", "Bravo", "Charlie"]
    assert all("side" not in s for s in app.store.config.stations)
    assert page.evaluate("TUNE.move") is None
    # And it still drags after all that.
    start_dragging("Alpha")
    page.mouse.up()
    page.wait_for_function("() => S.lib.stations.map((s) => s.name).join() === 'Bravo,Charlie,Alpha'")


def test_bands_switch_the_tuner_between_tags(page, player):
    app = player[0]
    app.store.config.stations = [{"name": n, "url": f"http://127.0.0.1:9/{n}", "tags": t} for n, t in (
        ("News 24", ["News"]), ("Jazz One", ["jazz"]), ("Talk Two", ["News", "london"]), ("Jazz Three", ["jazz", "london"]),
        ("Off Air", ["News"]))]
    app.store.config.stations[4]["tuner"] = False
    page.reload()
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(page.locator(".tuner-bands")).to_have_count(0)  # none picked yet
    # Picked in Settings › Radio.
    open_settings(page, "radio")
    bands = page.locator(".band-checks")
    sync_api.expect(bands.locator(".check span")).to_have_text(["jazz", "london", "News"])
    bands.get_by_role("checkbox", name="News", exact=True).check()
    sync_api.expect(bands.get_by_role("checkbox", name="News", exact=True)).to_be_focused()
    bands.get_by_role("checkbox", name="jazz", exact=True).check()
    page.wait_for_function("() => S.lib.config.tuner_bands.length === 2")
    assert app.store.config.tuner_bands == ["News", "jazz"]
    page.locator(".nav-item[data-view=radio]").click()
    switch = page.get_by_role("group", name="Band")
    sync_api.expect(switch.get_by_role("button")).to_have_text(["All", "jazz", "News"])
    sync_api.expect(switch.get_by_role("button", name="All")).to_have_attribute("aria-pressed", "true")
    assert tuner_names(page) == ["News 24", "Jazz One", "Talk Two", "Jazz Three"]
    # A band: its dial, its cards, the tag buttons in step, and the keyboard stays on it.
    switch.get_by_role("button", name="News").click()
    sync_api.expect(switch.get_by_role("button", name="News")).to_be_focused()
    sync_api.expect(switch.get_by_role("button", name="News")).to_have_attribute("aria-pressed", "true")
    assert tuner_names(page) == ["News 24", "Talk Two"]  # not Off Air: it's off the tuner
    # The switch, a band pressed, passes the accessibility checks in both themes.
    for theme in ("light", "dark"):
        open_settings(page, "general")
        page.locator("#appearance").select_option(theme)
        page.wait_for_function(f"() => document.documentElement.dataset.theme === '{theme}'")
        page.locator(".nav-item[data-view=radio]").click()
        assert not accessibility_problems(page), theme
    switch.get_by_role("button", name="News").focus()
    sync_api.expect(page.locator("#station-tags .chip[aria-pressed=true]")).to_have_text("News (3)")
    sync_api.expect(page.locator(".cards .card:visible .who .name")).to_have_text(["News 24", "Talk Two", "Off Air"])
    # Number keys are the band's presets.
    page.keyboard.press("2")
    page.wait_for_function("() => S.station && S.station.name === 'Talk Two'")
    # The tag buttons pick a band too; one that isn't a band leaves the switch on none.
    page.locator("#station-tags .chip", has_text="jazz").click()
    sync_api.expect(switch.get_by_role("button", name="jazz")).to_have_attribute("aria-pressed", "true")
    assert tuner_names(page) == ["Jazz One", "Jazz Three"]
    page.locator("#station-tags .chip", has_text="london").click()
    sync_api.expect(switch.locator("[aria-pressed=true]")).to_have_count(0)
    assert tuner_names(page) == ["Talk Two", "Jazz Three"]
    # A band with one station on the tuner still has its dial, and the switch to leave it.
    app.store.config.stations[2]["tags"] = ["london"]
    page.evaluate("loadState().then(renderView)")
    page.locator("#station-tags .chip", has_text="News").click()
    sync_api.expect(page.locator("#tuner .tuner-name")).to_have_count(1)
    switch.get_by_role("button", name="All").click()
    sync_api.expect(page.locator("#tuner .tuner-name")).to_have_count(4)
    # A tag with none on the tuner says so, and the switch stays.
    app.store.config.stations[4]["tags"] = ["weather"]
    page.evaluate("loadState().then(renderView)")
    page.locator("#station-tags .chip", has_text="weather").click()
    sync_api.expect(page.locator(".tuner-empty")).to_have_text("None of the weather stations are on the tuner.")
    sync_api.expect(switch).to_be_visible()
    # A band no station has now is listed, ticked, to let go of.
    for st in app.store.config.stations:
        st["tags"] = [t for t in st.get("tags", []) if t != "jazz"]
    page.evaluate("loadState()")
    open_settings(page, "radio")
    gone = page.locator(".band-checks").get_by_role("checkbox", name="jazz (no stations have it now)", exact=True)
    sync_api.expect(gone).to_be_checked()
    gone.uncheck()
    page.wait_for_function("() => S.lib.config.tuner_bands.join() === 'News'")
    sync_api.expect(page.locator(".band-checks").get_by_text("jazz")).to_have_count(0)
    # Unpicked: no switch.
    page.locator(".band-checks").get_by_role("checkbox", name="News", exact=True).uncheck()
    page.wait_for_function("() => S.lib.config.tuner_bands.length === 0")
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(page.locator(".tuner-bands")).to_have_count(0)


def test_settings_arranges_the_tuner_with_arrows_sides_and_dragging(page, player):
    app = player[0]
    app.store.config.stations = [{"name": n, "url": f"http://127.0.0.1:9/{n}"} for n in ("Alpha", "Bravo", "Charlie")]
    page.reload()
    open_settings(page, "radio")
    rows = page.locator("#tuner-list li")
    sync_api.expect(rows).to_have_count(3)
    sync_api.expect(page.locator("#tuner-list .tuner-preset")).to_have_text(["1", "2", "3"])
    # Down with the keyboard, which stays on the button.
    page.get_by_role("button", name="Move Alpha down").focus()
    page.keyboard.press("Enter")
    sync_api.expect(page.get_by_role("button", name="Move Alpha down")).to_be_focused()
    sync_api.expect(page.locator("#tuner-list .check span")).to_have_text(["Bravo", "Alpha", "Charlie"])
    assert [s["name"] for s in app.store.config.stations] == ["Bravo", "Alpha", "Charlie"]
    sync_api.expect(page.get_by_role("button", name="Move Bravo up")).to_be_disabled()
    # Where a name sits: Below, and back to Automatic.
    side = page.get_by_label("Where Charlie's name sits on the tuner")
    side.select_option("below")
    page.wait_for_function("() => S.lib.stations[2].side === 'below'")
    sync_api.expect(page.get_by_label("Where Charlie's name sits on the tuner")).to_be_focused()
    page.locator(".nav-item[data-view=radio]").click()
    assert tuner_sides(page) == ["above", "below", "below"]
    open_settings(page, "radio")
    page.get_by_label("Where Charlie's name sits on the tuner").select_option("auto")
    page.wait_for_function("() => !('side' in S.lib.stations[2])")
    # Off the tuner: no number, and no side to choose.
    page.get_by_role("checkbox", name="Alpha", exact=True).uncheck()
    sync_api.expect(page.locator("#tuner-list .tuner-preset")).to_have_text(["1", "", "2"])
    sync_api.expect(page.get_by_label("Where Alpha's name sits on the tuner")).to_be_disabled()
    # Dragging a row: Charlie to the top.
    page.locator("#tuner-list li", has_text="Charlie").locator(".grip").drag_to(
        page.locator("#tuner-list li", has_text="Bravo"), target_position={"x": 40, "y": 3})
    sync_api.expect(page.locator("#tuner-list .check span")).to_have_text(["Charlie", "Bravo", "Alpha"])
    assert [s["name"] for s in app.store.config.stations] == ["Charlie", "Bravo", "Alpha"]


def test_the_bars_controls_dont_run_into_each_other_on_a_narrow_window(page):
    """Between the narrow layout (760px) and 1000px, Sleep and the volume
    ran into the play buttons."""
    for width in (780, 800, 900, 1000, 1280):
        page.set_viewport_size({"width": width, "height": 720})
        repeat, sleep = page.evaluate("""() => [document.querySelector('#btn-repeat').getBoundingClientRect().right,
                                                document.querySelector('.sleep').getBoundingClientRect().left]""")
        assert sleep > repeat + 8, width
    # Narrower still, the bar's the narrow layout's, one column.
    page.set_viewport_size({"width": 700, "height": 720})
    assert len(page.evaluate("getComputedStyle(document.querySelector('.bar')).gridTemplateColumns").split()) == 1


def test_home_and_discover(page, player):
    import json as _json
    from station_player.picks import Picks

    app = player[0]
    picks_feed = {"title": "Rebirth exclusives", "picks": [
        {"title": "Rebirth Classics", "text": "Old skool all day.", "button": "Play the mix", "station": "http://127.0.0.1:9/classics"},
        {"title": "Never now", "station": "http://127.0.0.1:9/never", "ends": "2000-01-01"},
    ]}
    app.picks = Picks(player[2] / "picks", fetch=lambda url, limit: (_json.dumps(picks_feed).encode(), ""))
    app.picks.refresh()
    app.directory.popular = lambda country="", kind="news", extra=None: [
        {"name": f"{kind.title()} One", "url": f"http://127.0.0.1:9/{kind}", "logo": "", "votes": 1}]
    page.evaluate("HOME.fetched = 0")  # the window opened with the shipped picks
    page.locator(".nav-item[data-view=home]").click()
    sync_api.expect(page.locator("#view h1")).to_have_text(re.compile(r"^Good (morning|afternoon|evening|night)$"))
    picks = page.locator("#home-picks")
    sync_api.expect(picks.locator("h2")).to_have_text("Rebirth exclusives")
    sync_api.expect(picks.locator(".pick")).to_have_count(1)  # the other one ended long ago
    sync_api.expect(page.locator(".home .tile", has_text="Test FM")).to_be_visible()
    # Each section's button beside its heading, even across a wide window.
    size = page.viewport_size
    page.set_viewport_size({"width": 1800, "height": 1000})
    for heading, button in (("Your favourite stations", "All stations"), ("Discover", "Open Discover")):
        head = page.locator(".home .section-head").filter(has=page.get_by_role("heading", name=heading, exact=True))
        h2, btn = head.locator("h2").bounding_box(), head.get_by_role("button", name=button).bounding_box()
        assert 0 <= btn["x"] - (h2["x"] + h2["width"]) <= 24, heading
    page.set_viewport_size(size)
    # A pick plays straight away, and joins Recently played.
    picks.get_by_role("button", name="Play the mix: Rebirth Classics").click()
    page.wait_for_function("() => S.mode === 'radio' && S.station.url === 'http://127.0.0.1:9/classics'")
    page.wait_for_function("() => (S.lib.recent_stations || []).some(r => r.url === 'http://127.0.0.1:9/classics')")
    # Times of day, by this computer's clock (overnight too).
    assert page.evaluate("""() => [
      pickNow({from: "06:00", to: "11:00"}, new Date(2026, 0, 5, 7, 30)),
      pickNow({from: "06:00", to: "11:00"}, new Date(2026, 0, 5, 11, 0)),
      pickNow({from: "18:00", to: "06:00"}, new Date(2026, 0, 5, 2, 0)),
      pickNow({from: "18:00", to: "06:00"}, new Date(2026, 0, 5, 12, 0)),
      pickNow({days: ["sat", "sun"]}, new Date(2026, 0, 5, 12, 0)),
      pickNow({days: ["mon"]}, new Date(2026, 0, 5, 12, 0)),
      pickNow({starts: "2026-01-06"}, new Date(2026, 0, 5, 12, 0)),
    ]""") == [True, False, True, False, False, True, False]
    # Discover's rows: each kind under its own heading, its stations to play.
    sync_api.expect(page.locator(".home .discover-rows h3")).to_have_text(["News and talk", "Music", "Sport"])
    # Asked again with the same answer, the rows aren't drawn again (the keyboard keeps its place).
    page.locator("#discover-news .tile").first.focus()
    page.evaluate("DISCOVER.rows.news.at = 0; loadDiscoverRow('news')")
    page.wait_for_function("() => Date.now() - DISCOVER.rows.news.at < 5000")
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Listen to News One"
    page.locator("#discover-music .tile", has_text="Music One").click()
    sync_api.expect(page.get_by_role("button", name="Sport on the globe")).to_have_text("On the globe ›")
    page.wait_for_function("() => S.station && S.station.url === 'http://127.0.0.1:9/music' && S.station.preview")
    # And a way onto the globe: news and talk.
    page.get_by_role("button", name="News and talk on the globe").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Discover")
    sync_api.expect(page.locator(".nav-item[data-view=discover]")).to_have_attribute("aria-current", "true")
    sync_api.expect(page.locator("#globe")).to_be_focused()
    sync_api.expect(page.locator(".globe-kinds [data-kind=news]")).to_have_attribute("aria-pressed", "true")
    # And to sport.
    # The Discover page has the rows too, below its search and globe (which it opens on).
    sync_api.expect(page.locator(".discover .discover-rows h2")).to_have_text(["News and talk", "Music", "Sport"])
    assert page.evaluate("""() => document.querySelector('.discover .finder')
        .compareDocumentPosition(document.querySelector('.discover .discover-rows')) & Node.DOCUMENT_POSITION_FOLLOWING""")
    page.locator(".nav-item[data-view=home]").click()
    page.get_by_role("button", name="Sport on the globe").click()
    sync_api.expect(page.locator(".globe-kinds [data-kind=sport]")).to_have_attribute("aria-pressed", "true")
    # And to searching, for what's typed on Home.
    page.locator(".nav-item[data-view=home]").click()
    page.locator(".home").get_by_role("searchbox", name="Station name").fill("jazz fm")
    page.locator(".home").get_by_role("button", name="Search").click()
    sync_api.expect(page.locator("#finder-q")).to_be_focused()
    sync_api.expect(page.locator("#finder-q")).to_have_value("jazz fm")
    sync_api.expect(page.locator(".finder-list")).to_be_visible()
    # The Radio page points here.
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Open Discover").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Discover")
    sync_api.expect(page.locator("#globe")).to_be_visible()  # back on the globe after searching
    # A reload stays put; a new window opens on the Radio page.
    page.reload()
    sync_api.expect(page.locator("#view h1")).to_have_text("Discover")
    other = page.context.new_page()
    other.goto(player[1])
    other.wait_for_function("() => S.view.type === 'radio'")
    other.close()
    # Or on Home, if Settings › General says so.
    open_settings(page, "general")
    page.get_by_label("Open on").select_option("home")
    other = page.context.new_page()
    other.goto(player[1])
    sync_api.expect(other.locator("#view .home")).to_be_visible()
    other.close()


def test_discovers_rows_say_once_when_the_directory_cant_be_reached(page):
    page.locator(".nav-item[data-view=home]").click()  # (the tests' directory is offline)
    sync_api.expect(page.locator(".home .discover-rows > p.help")).to_contain_text("radio-browser.info")
    sync_api.expect(page.locator(".home .discover-rows > p.help")).to_have_count(1)
    sync_api.expect(page.locator(".home .discover-row h3")).to_have_text(["Search"])  # Search still there


def test_home_tiles_and_picks_pause_while_playing(page, player, tone_station):
    import json as _json
    from station_player.picks import Picks

    app = player[0]
    app.store.config.stations = [{"name": "Tone FM", "url": f"{tone_station}?1"}]
    feed = {"title": "From Rebirth", "picks": [{"title": "The mix", "button": "Play the mix", "station": f"{tone_station}?2"}]}
    app.picks = Picks(player[2] / "picks", fetch=lambda url, limit: (_json.dumps(feed).encode(), ""))
    app.picks.refresh()
    page.evaluate("HOME.fetched = 0; loadState()")
    page.locator(".nav-item[data-view=home]").click()
    # A station's tile: Listen, then Pause.
    tile = page.locator("#view .tile", has_text="Tone FM")
    sync_api.expect(tile).to_have_attribute("aria-label", "Listen to Tone FM")
    tile.click()
    page.wait_for_function("() => S.mode === 'radio' && S.station.name === 'Tone FM' && !audio.paused", timeout=10000)
    sync_api.expect(tile).to_have_attribute("aria-label", "Pause Tone FM")
    sync_api.expect(tile).to_have_class(re.compile(r"\blive\b"))
    tile.click()
    page.wait_for_function("() => audio.paused")
    sync_api.expect(tile).to_have_attribute("aria-label", "Listen to Tone FM")
    # A pick's button turns to Pause while its station plays.
    picks = page.locator("#home-picks")
    picks.get_by_role("button", name="Play the mix: The mix").click()
    page.wait_for_function("() => S.mode === 'radio' && S.station.url.endsWith('?2') && !audio.paused", timeout=10000)
    pause = picks.get_by_role("button", name="Pause: The mix")
    sync_api.expect(pause).to_have_text("Pause")
    # Home looks at the picks again every minute: still Pause while it plays.
    assert page.evaluate("syncHome(), document.querySelector('#home-picks .listen').getAttribute('aria-label')") == "Pause: The mix"
    pause.click()
    page.wait_for_function("() => audio.paused")
    sync_api.expect(picks.get_by_role("button", name="Play the mix: The mix")).to_have_text("Play the mix")


def test_pausing_while_a_station_connects_stays_paused_when_the_relay_fails(page, tone_station):
    # The relay won't play a station on this computer (not the public
    # internet), so the page falls back to playing it directly. A pause
    # before that happens is kept: it used to start playing anyway.
    page.evaluate(f"playStation({{ name: 'Tone', url: '{tone_station}?3', preview: true }}); audio.pause()")
    page.wait_for_function("() => S.radioSrc === S.station.url", timeout=10000)  # fallen back
    page.wait_for_timeout(500)
    assert page.evaluate("audio.paused && radioDirect.paused && radioRelay.paused")
    # Not paused, the fallback plays as before.
    page.evaluate(f"playStation({{ name: 'Tone', url: '{tone_station}?4', preview: true }})")
    page.wait_for_function("() => S.radioSrc === S.station.url && audio === radioDirect && !audio.paused", timeout=10000)


def test_seeking_back_near_the_end_doesnt_start_the_next_track_early(page):
    page.locator("#view tbody tr").nth(1).dblclick()  # "Two", 3 s
    page.wait_for_function("() => handoffTimer !== null", timeout=10000, polling=5)
    page.evaluate("audio.currentTime = 0.5")
    page.wait_for_timeout(400)
    assert page.evaluate("current().name") == "Two"
    assert page.evaluate("decks.filter(d => !d.paused).length") == 1
    page.wait_for_function("() => current().name === 'Three'", timeout=10000)
    page.wait_for_timeout(400)
    assert page.evaluate("decks.filter(d => !d.paused).length") == 1


def test_track_changes_leave_keyboard_focus_alone(page):
    page.locator("#view tbody tr").nth(0).dblclick()
    nav = page.locator("#nav-folders .nav-item").first
    nav.focus()
    page.wait_for_function("() => current() && current().name === 'Two'", timeout=10000)
    assert page.evaluate("document.activeElement === document.querySelector('#nav-folders .nav-item')")


def test_add_to_queue_while_on_the_radio_plays_that_track(page):
    rows = page.locator("#view tbody tr")
    rows.nth(0).dblclick()
    rows.nth(2).focus()
    page.keyboard.press("q")  # "Three" queued
    page.evaluate("playStation(S.lib.stations[0], { autoplay: false })")
    rows.nth(3).focus()
    page.keyboard.press("q")
    page.wait_for_function("() => S.mode === 'track' && current().name === 'Quiet'")
    assert page.evaluate("S.upNext.map(t => t.name)") == ["Three"]


def test_reordering_the_queue_keeps_focus(page):
    rows = page.locator("#view tbody tr")
    rows.nth(0).dblclick()
    for i in (2, 3):
        rows.nth(i).focus()
        page.keyboard.press("q")
    page.locator(".nav-item[data-view=upnext]").click()
    page.locator("button[aria-label='Move Quiet up']").focus()
    page.keyboard.press("Enter")
    assert page.evaluate("S.upNext.map(t => t.name)") == ["Quiet", "Three"]
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Move Quiet down"


# ---- 0.4.0: my playlists, crossfade, recording, own window ----------------

def answer_prompts(page, *answers):
    """Answer the next prompt() dialogs in turn; confirm() gets True."""
    queue = list(answers)
    seen = []

    def handle(dialog):
        seen.append(dialog.message)
        if dialog.type == "prompt":
            dialog.accept(queue.pop(0))
        else:
            dialog.accept()
    page.on("dialog", handle)
    return seen


def row_names(page):
    return page.locator("#view tbody tr td.title").all_inner_texts()


def open_menu(page, index):
    row = page.locator("#view tbody tr").nth(index)
    row.hover()
    row.locator(".row-more").click()


def test_make_and_edit_a_playlist(page):
    answer_prompts(page, "Road trip", "Evenings")
    page.locator("#btn-new-playlist").click()
    page.wait_for_selector("#view h1:has-text('Road trip')")
    assert "This playlist is empty" in page.locator("#view").inner_text()
    page.locator("#nav-folders .nav-item").first.click()
    page.wait_for_selector("#view tbody tr")
    for i in (1, 0, 2):
        open_menu(page, i)
        page.locator("#track-menu button", has_text="Add to playlist…").click()
        page.locator("#track-menu button", has_text="Road trip").click()
    page.locator("#nav-mine .nav-item", has_text="Road trip").click()
    page.wait_for_selector("#view h1:has-text('Road trip')")
    page.wait_for_function("() => document.querySelectorAll('#view tbody tr').length === 3")
    assert row_names(page) == ["Two", "One", "Three"]
    assert page.locator("#nav-mine .count").inner_text() == "3"

    # Alt+Up moves a track and keeps it focused; Delete removes one.
    page.locator("#view tbody tr").nth(1).focus()
    page.keyboard.press("Alt+ArrowUp")
    page.wait_for_function("() => document.querySelector('#view tbody tr td.title').textContent === 'One'")
    assert row_names(page) == ["One", "Two", "Three"]
    assert page.evaluate("document.activeElement.querySelector('td.title').textContent") == "One"
    page.keyboard.press("Delete")
    page.wait_for_function("() => document.querySelectorAll('#view tbody tr').length === 2")
    assert row_names(page) == ["Two", "Three"]

    # Drag "Three" above "Two".
    rows = page.locator("#view tbody tr")
    rows.nth(1).drag_to(rows.nth(0), target_position={"x": 20, "y": 2})
    page.wait_for_function("() => document.querySelector('#view tbody tr td.title').textContent === 'Three'")

    page.locator("#view button", has_text="Rename").click()
    page.wait_for_selector("#view h1:has-text('Evenings')")
    assert page.locator("#nav-mine .nav-item", has_text="Evenings").count() == 1

    href = page.locator("#view a", has_text="Export M3U").get_attribute("href")
    m3u = page.evaluate("async (h) => (await fetch(h)).text()", href)
    assert m3u.startswith("#EXTM3U\n#PLAYLIST:Evenings\n") and "03 Three.wav" in m3u

    page.locator("#view button", has_text="Delete").click()
    page.wait_for_function("() => !document.querySelector('#nav-mine .nav-item')")


def test_copy_a_playlist_and_save_the_queue(page):
    answer_prompts(page, "My copy", "Saved queue")
    page.locator("#view button", has_text="Copy to My playlists").click()
    page.wait_for_selector("#view h1:has-text('My copy')")
    assert row_names(page) == ["One", "Two", "Three", "Quiet"]
    rows = page.locator("#view tbody tr")
    rows.nth(1).dblclick()
    rows.nth(3).focus()
    page.keyboard.press("n")
    page.locator(".nav-item[data-view=upnext]").click()
    page.locator("#view button", has_text="Save as a playlist").click()
    page.wait_for_selector("#view h1:has-text('Saved queue')")
    assert row_names(page) == ["Two", "Quiet", "Three", "Quiet"]  # in play order


def test_missing_tracks_can_be_removed_from_my_playlists(page, player):
    app, _, tmp = player
    ids = [t["id"] for t in app.library.playlist_detail(app.library.playlist_summaries()[0]["id"])["tracks"]]
    app.create_playlist("Mix", ids[:2])
    (tmp / "Music" / "01 One.wav").unlink()
    app.rescan()
    page.reload()
    page.locator("#nav-mine .nav-item").first.click()
    page.wait_for_selector("#view tbody tr.missing")
    open_menu(page, 0)
    items = page.locator("#track-menu button").all_inner_texts()
    assert items == ["Move down", "Remove from this playlist"]
    page.locator("#track-menu button", has_text="Remove").click()
    page.wait_for_function("() => document.querySelectorAll('#view tbody tr').length === 1")
    assert row_names(page) == ["Two"]


def test_crossfade(page):
    page.evaluate("localStorage.setItem('sp.crossfade', '0.6')")
    page.reload()
    page.wait_for_selector("#view tbody tr")
    page.evaluate("""() => {
      window.fades = [];
      setInterval(() => { if (X.timer) fades.push([performance.now(), decks.map(d => d.paused ? null : d.volume)]); }, 20);
    }""")
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => current().name === 'Two' && X.timer === null && fades.length > 0", timeout=10000)
    fades = page.evaluate("fades")
    span = fades[-1][0] - fades[0][0]
    assert 350 < span < 900, span
    # Both tracks play during the fade, at less than full volume, the
    # new one rising and the old one falling.
    middle = [v for _, v in fades if None not in v and 0.05 < min(v)]
    assert middle, fades
    assert all(max(v) < 0.8 for v in middle)
    assert fades[0][1][0] == pytest.approx(0.8, abs=0.1) or fades[0][1][1] == pytest.approx(0.8, abs=0.1)
    page.wait_for_timeout(100)
    assert page.evaluate("decks.filter(d => !d.paused).length") == 1
    assert page.evaluate("audio.volume") == pytest.approx(0.8)


def test_pausing_during_a_crossfade_stops_both_tracks(page):
    page.evaluate("localStorage.setItem('sp.crossfade', '0.6')")
    page.reload()
    page.wait_for_selector("#view tbody tr")
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => X.timer !== null", timeout=10000, polling=10)
    page.locator("#btn-play").click()
    assert page.evaluate("decks.every(d => d.paused)")
    assert page.evaluate("X.timer === null && fadeMul.every(m => m === 1)")
    assert page.evaluate("current().name") == "Two"
    page.locator("#btn-play").click()
    page.wait_for_function("() => !audio.paused && audio.volume > 0.79")


def test_crossfade_setting(page):
    open_settings(page, "playback")
    slider = page.locator("#crossfade")
    slider.focus()
    for _ in range(4):
        page.keyboard.press("ArrowRight")
    assert page.locator("output[for=crossfade]").inner_text() == "4 s"
    assert page.evaluate("localStorage.getItem('sp.crossfade')") == "4"


def test_record_a_station(page, player):
    from station_player.recorder import Recorder
    from test_recorder import FakeStream, Opener

    app, _, tmp = player
    # A station sending a real (WAV) sound, so the recording plays back.
    sound = tone(tmp / "station.wav", 2.0, 0.3).read_bytes()
    app.recorder = Recorder(tmp / "rec", opener=Opener(FakeStream(sound, ctype="audio/wav")))
    page.locator(".nav-item[data-view=radio]").click()
    card = page.locator(".card", has_text="Test FM")
    card.locator(".rec-btn").click()
    page.wait_for_function("() => document.querySelector('#rec-status').textContent.includes('Recording Test FM')")
    page.wait_for_function("() => document.querySelector('.card .rec').textContent.includes('MB')")
    assert card.locator(".rec-btn").inner_text() == "Stop recording"
    seen = []
    page.once("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    page.locator("#btn-quit").click()
    assert "recording" in seen[0]
    card.locator(".rec-btn").click()
    page.wait_for_function("() => document.querySelector('.card .rec').textContent.startsWith('Saved Test FM')")
    assert page.locator("#rec-status").is_hidden()
    assert len(list((tmp / "rec").glob("Test FM *.wav"))) == 1
    # The buttons stay inside the card, even at its narrowest.
    page.evaluate("document.querySelector('.cards').style.gridTemplateColumns = 'repeat(auto-fill, 220px)'")
    assert page.evaluate("""() => [...document.querySelectorAll('.card')].every(c => {
      const box = c.getBoundingClientRect();
      return [...c.querySelectorAll('button')].every(b => b.getBoundingClientRect().right <= box.right + 0.5);
    })""")
    # Play it: the recordings folder joins the music folders.
    card.locator(".rec-play").click()
    page.wait_for_function("() => S.mode === 'track' && current().name.startsWith('Test FM') && !audio.paused")
    assert app.store.config.music_folders[-1] == str((tmp / "rec").resolve())
    assert page.locator("#view h1").inner_text() == "rec"


def test_own_window_setting(page, player):
    app, _, _ = player
    app.window_browser = None  # the page loaded with whatever this machine has
    page.reload()
    page.wait_for_selector("#view")
    open_settings(page, "general")
    assert page.locator("input[data-key=window]").count() == 0
    assert "Microsoft Edge" in page.locator("#view").inner_text()
    app.window_browser = "Google Chrome"
    page.reload()
    page.wait_for_selector("#view")
    open_settings(page, "general")
    box = page.locator("input[data-key=window]")
    assert box.is_checked()
    box.uncheck()
    page.wait_for_function("() => S.lib.config.own_window === false")
    assert app.store.config.own_window is False


def test_saving_the_queue_with_repeat_all_lists_each_track_once(page):
    answer_prompts(page, "Loop")
    page.locator("#btn-repeat").click()  # repeat all
    page.locator("#view tbody tr").nth(2).dblclick()
    page.wait_for_function("() => current() && current().name === 'Three'")
    page.locator(".nav-item[data-view=upnext]").click()
    page.locator("#view button", has_text="Save as a playlist").click()
    page.wait_for_selector("#view h1:has-text('Loop')")
    assert row_names(page) == ["Three", "Quiet", "One", "Two"]


def test_open_with_plays_the_file(page, player):
    app, _, tmp = player
    song = tone(tmp / "Downloads" / "Opened Song.wav", 3.0, 0.4)
    app.open_files([str(song)])
    page.wait_for_function("() => S.mode === 'track' && current().name === 'Opened Song' && !audio.paused",
                           timeout=5000)
    assert page.locator("#view h1").inner_text() == "Opened files"
    assert page.locator("#nav-folders .nav-item", has_text="Opened files").count() == 1
    # Reopening the player later doesn't play it again.
    page.locator("#btn-play").click()
    page.reload()
    page.wait_for_selector("#view tbody tr")
    page.wait_for_timeout(2000)
    assert page.evaluate("audio.paused")


def test_a_window_opened_for_a_file_plays_it(browser, player):
    app, url, tmp = player
    song = tone(tmp / "Downloads" / "Fresh.wav", 3.0, 0.4)
    app.open_files([str(song)])
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.goto(url)
    pg.wait_for_function("() => S.mode === 'track' && current().name === 'Fresh'", timeout=10000)
    ctx.close()


def test_install_as_an_app(page):
    open_settings(page, "general")
    assert page.locator("#btn-install").count() == 0
    page.evaluate("""() => {
      const e = new Event("beforeinstallprompt", { cancelable: true });
      e.prompt = () => { window.prompted = true; };
      e.userChoice = Promise.resolve({ outcome: "accepted" });
      dispatchEvent(e);
    }""")
    page.locator("#btn-install").click()
    assert page.evaluate("window.prompted === true")
    page.wait_for_function("() => !document.querySelector('#btn-install')")
    manifest = page.evaluate("async () => (await fetch('/manifest.webmanifest')).json()")
    assert manifest["name"] == "Station Player" and manifest["display"] == "standalone"
    assert {i["sizes"] for i in manifest["icons"]} == {"192x192", "512x512"}


def _offline_app(store):
    app = PlayerApp(store)
    app.directory = Directory(fetch=offline)
    return app


def test_window_opened_while_the_player_is_off_starts_it_and_waits(browser, tmp_path):
    store = ConfigStore(tmp_path / "home")
    server = make_server(_offline_app(store), port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = browser.new_context()
    try:
        pg = ctx.new_page()
        pg.goto(f"http://127.0.0.1:{port}/")
        pg.evaluate("navigator.serviceWorker.ready.then(() => true)")
        server.shutdown()
        server.server_close()
        # Opened from the Dock with the player off: a page that starts it.
        pg.goto(f"http://127.0.0.1:{port}/", wait_until="commit")
        sync_api.expect(pg.locator("#offline-status")).to_contain_text("Starting Station Player")
        # The player comes back on the same address: the window opens it.
        server = make_server(_offline_app(store), port=port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        pg.wait_for_selector(".sidebar", timeout=10000)
        assert pg.url == f"http://127.0.0.1:{port}/"
    finally:
        ctx.close()
        server.shutdown()
        server.server_close()


def test_plays_are_logged_for_the_play_log(page, player):
    from datetime import date
    app = player[0]
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => current() && current().name === 'Two'", timeout=10000)
    today = date.today()
    deadline = time.monotonic() + 5
    while not app.play_log.entries(today, today) and time.monotonic() < deadline:
        time.sleep(0.1)
    [entry] = app.play_log.entries(today, today)
    assert entry["title"] == "One" and 1 <= entry["seconds"] <= 3


def test_sleep_timer(page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # After this track: it plays to the end, then the next one waits, paused.
    page.locator("#sleep").select_option("track")
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => current().name === 'Two' && audio.paused && !SLEEP.track", timeout=10000)
    assert page.evaluate("decks.every(d => d.paused)")
    assert page.locator("#sleep").input_value() == ""
    # In a number of minutes (here a second and a half): fades, then stops.
    page.locator("#btn-play").click()
    page.evaluate("setSleep(0.025)")
    assert page.locator("#sleep").input_value() == "on"
    assert "Sleep in 1 min" in page.locator("#sleep option[value=on]").inner_text()
    page.wait_for_function("() => audio.paused && SLEEP.at === 0", timeout=5000)
    assert page.evaluate("volMul.sleep") == 1 and page.evaluate("audio.volume") == pytest.approx(0.8)
    assert not errors


def test_alarm_plays_and_fades_in(page, player):
    app = player[0]
    ring(app)
    page.wait_for_function("() => !audio.paused && S.mode === 'track'", timeout=5000)
    assert page.evaluate("ALARM.timer !== null && volMul.alarm < 0.2")
    # A sleep timer set meanwhile (a snooze) doesn't undo the fade-in.
    page.evaluate("setSleep(15)")
    page.wait_for_timeout(600)
    assert page.evaluate("audio.volume") < 0.2
    assert page.evaluate("audio.volume") < 0.2
    # It plays once, not again on the next check.
    page.evaluate("pauseAll()")
    page.wait_for_timeout(1500)
    assert page.evaluate("audio.paused")


def test_phone_remote_commands_reach_the_page(page, player):
    app = player[0]
    app.store.config.remote = True
    page.evaluate("loadState()")
    pid = next(iter(app.library.playlists))
    app.remote_command({"cmd": "playlist", "id": pid})
    page.wait_for_function("() => !audio.paused && S.mode === 'track'", timeout=5000)
    app.remote_command({"cmd": "volume", "value": 0.25})
    page.wait_for_function("() => Number($('#volume').value) === 0.25", timeout=5000)
    deadline = time.monotonic() + 5
    while app.player_status.get("volume") != 0.25 and time.monotonic() < deadline:
        time.sleep(0.1)
    assert app.player_status["playing"] is True and app.player_status["title"]
    app.remote_command({"cmd": "toggle"})
    page.wait_for_function("() => audio.paused", timeout=5000)
    app.remote_command({"cmd": "sleep", "minutes": 30})
    page.wait_for_function("() => SLEEP.at > 0", timeout=5000)


def test_play_log_and_remote_settings(page, player):
    app = player[0]
    app.store.config.remote_port = 0
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_settings(page, "log")
    href = page.locator("#log-download").get_attribute("href")
    assert href.startswith("/api/playlog.csv?from=") and "&to=" in href
    page.locator("#tab-remote").click()
    page.locator("input[data-key=remote]").check()
    page.wait_for_function("() => S.lib.remote && S.lib.remote.on")
    if page.evaluate("S.lib.remote.url"):  # the test machine is on a network
        page.wait_for_function("() => { const i = document.querySelector('.remote-box img'); return i && i.naturalWidth > 0; }")
        old = app.store.config.remote_token
        page.locator("#btn-new-link").click()
        page.wait_for_function(f"() => !S.lib.remote.url.includes({old!r})")
    page.locator("input[data-key=remote]").uncheck()
    page.wait_for_function("() => !S.lib.remote.on")
    assert app.remote_server is None
    assert not errors


class FakePicker:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def pick(self, kind):
        self.asked.append(kind)
        return self.answer


def test_welcome_screen_adds_music(browser, tmp_path):
    home = tmp_path / "user"
    tone(home / "Music" / "Found.wav", 1.0, 0.3)
    other = tone(tmp_path / "Elsewhere" / "Chosen.wav", 1.0, 0.3).parent
    store = ConfigStore(tmp_path / "conf")
    app = _offline_app(store)
    app.suggest_home = home
    app.picker = FakePicker({"path": str(other)})
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = browser.new_context()
    try:
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        # Nothing set up yet: the welcome screen, with the Music folder it found.
        sync_api.expect(pg.locator("#view h1")).to_have_text("Welcome to Station Player")
        found = pg.locator(".suggestion", has_text="Music folder")
        sync_api.expect(found).to_contain_text("1 song")
        found.get_by_role("button").click()
        sync_api.expect(found.locator(".added-mark")).to_be_visible()
        sync_api.expect(pg.locator(".toast").first).to_contain_text("Added")
        assert store.config.music_folders == [str((home / "Music").resolve())]
        # The computer's own folder chooser adds another.
        pg.locator("#add-folder").click()
        pg.wait_for_function("() => (S.lib.sources || []).length === 2")
        assert app.picker.asked == ["folder"]
        pg.locator("#btn-start-listening").click()
        pg.wait_for_selector("#view tbody tr")
        assert not errors
    finally:
        ctx.close()
        server.shutdown()
        server.server_close()


def test_settings_open_on_general_first_and_backup_last(page, player):
    page.locator(".nav-item[data-view=settings]").click()
    tabs = page.locator("#main .tabs [role=tab]")
    assert tabs.all_inner_texts() == ["General", "Music", "Playback", "Radio", "Alarm & sleep",
                                      "Phone remote", "In the car", "Play log", "Backup"]
    sync_api.expect(page.locator("#tab-general")).to_have_attribute("aria-selected", "true")
    sync_api.expect(page.locator("#settings-page h2").first).to_have_text("General")
    sync_api.expect(page.locator("#btn-check-update")).to_be_visible()
    # A window left on the tab's old name ("app") opens on General too,
    # as does the Mac app's Settings… and Check for Updates….
    page.evaluate("show({ type: 'settings', tab: 'app' })")
    sync_api.expect(page.locator("#tab-general")).to_have_attribute("aria-selected", "true")
    open_settings(page, "music")
    page.evaluate("window.stationApp.show('settings')")
    sync_api.expect(page.locator("#tab-general")).to_have_attribute("aria-selected", "true")


def test_music_settings_page(page, player):
    app, _, tmp = player
    app.picker = FakePicker({"cancelled": True})
    open_settings(page, "music")
    card = page.locator(".source", has_text="Music")
    sync_api.expect(card).to_contain_text("4 tracks")
    # Arrow keys move between the settings pages.
    page.locator("#tab-music").focus()
    page.keyboard.press("ArrowRight")
    sync_api.expect(page.locator("#tab-playback")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("ArrowLeft")
    sync_api.expect(page.locator("#tab-music")).to_be_focused()
    # Cancelling the chooser changes nothing.
    page.locator("#add-playlists").click()
    page.wait_for_timeout(300)
    assert app.picker.asked == ["file"] and len(app.store.config.music_folders) == 1
    # A computer with no chooser offers the path box instead.
    import station_player.setup as setup

    class NoPicker:
        def pick(self, kind):
            raise setup.PickerUnavailable("No folder window on this computer")
    app.picker = NoPicker()
    page.locator("#add-folder").click()
    sync_api.expect(page.locator("details.typed")).to_have_attribute("open", "")
    sync_api.expect(page.locator(".toast.error")).to_contain_text("type the path")
    # Removing a folder leaves its files alone.
    page.locator(".source", has_text="Music").get_by_role("button", name="Remove").click()
    page.wait_for_function("() => S.lib.sources.length === 0")
    assert (tmp / "Music" / "01 One.wav").exists()


def test_edit_test_and_move_stations(page, player):
    app = player[0]
    app.store.config.stations.append({"name": "Second FM", "url": "http://127.0.0.1:9/two"})
    page.evaluate("loadState()")
    app.test_station = lambda url: {"ok": True, "type": "audio/mpeg", "name": "Tested FM", "url": url}
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Edit Test FM").click()
    card = page.locator(".card", has=page.locator("form.edit"))
    card.get_by_role("button", name="Test", exact=True).click()
    sync_api.expect(card.locator(".test-result")).to_contain_text("It works: Tested FM")
    card.get_by_label("Name").fill("Renamed FM")
    card.get_by_role("button", name="Save", exact=True).click()
    sync_api.expect(page.locator(".toast").last).to_contain_text("Saved Renamed FM")
    assert app.store.config.stations[0]["name"] == "Renamed FM"
    page.get_by_role("button", name="Edit Renamed FM").click()
    page.get_by_role("button", name="Move Renamed FM down").click()
    page.wait_for_function("() => S.lib.stations[1].name === 'Renamed FM'")
    assert [s["name"] for s in app.store.config.stations] == ["Second FM", "Renamed FM"]
    sync_api.expect(page.get_by_role("button", name="Move Renamed FM up")).to_be_focused()
    page.keyboard.press("Escape")
    sync_api.expect(page.locator("form.edit")).to_have_count(0)
    sync_api.expect(page.get_by_role("button", name="Edit Renamed FM")).to_be_focused()


def test_recordings_page(page, player):
    from station_player.recorder import Recorder
    from test_recorder import FakeStream, Opener

    app, _, tmp = player
    sound = tone(tmp / "station.wav", 2.0, 0.3).read_bytes()
    app.recorder = Recorder(tmp / "rec", opener=Opener(FakeStream(sound, ctype="audio/wav")))
    (tmp / "rec").mkdir()
    tone(tmp / "rec" / "Old FM 2026-10-01 07.30.wav", 1.0, 0.3)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.locator(".nav-item[data-view=recordings]").click()
    row = page.locator(".recording", has_text="Old FM")
    sync_api.expect(row.locator(".name")).to_contain_text("Old FM ·")
    row.get_by_role("button", name="Edit").click()
    sync_api.expect(page.locator("#rec-label-0")).to_be_focused()
    page.locator("#rec-label-0").fill("Breakfast show")
    page.locator("#rec-tags-0").fill("interview, live")
    page.get_by_role("button", name="Save", exact=True).click()
    row = page.locator(".recording", has_text="Breakfast show")
    sync_api.expect(row.locator(".tag")).to_have_count(2)
    sync_api.expect(page.get_by_role("button", name="Edit Breakfast show")).to_be_focused()
    # Tags filter the list; so does the search box.
    page.locator(".tag-filter .chip", has_text="interview").click()
    sync_api.expect(page.locator(".recording")).to_have_count(1)
    page.locator("#rec-search").fill("nothing like this")
    sync_api.expect(page.locator(".recording")).to_have_count(0)
    sync_api.expect(page.locator("#rec-search")).to_be_focused()
    page.locator("#rec-search").fill("")
    # Plays without leaving the page, under its label.
    row.get_by_role("button", name="Play Breakfast show").click()
    page.wait_for_function("() => S.mode === 'track' && current().name === 'Breakfast show' && !audio.paused")
    assert page.evaluate("S.view.type") == "recordings"
    assert "Old FM" in page.locator("#now-sub").inner_text()
    assert not errors


def test_clock_page_and_alarms(page, player):
    app = player[0]
    page.on("dialog", lambda d: d.accept())
    page.locator(".nav-item[data-view=clock]").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Clock")
    sync_api.expect(page.locator(".clock-hero .digits .hm")).not_to_be_empty()
    sync_api.expect(page.locator(".next-alarm")).to_have_text("No alarms on")
    # The clock face, remembered next time.
    page.get_by_role("button", name="Clock face").click()
    sync_api.expect(page.locator(".clock-hero svg.analogue")).to_be_visible()
    page.wait_for_function("() => document.querySelector('[data-hand=m]').getAttribute('transform')")
    assert page.evaluate("store('clock-face')") == "analogue"
    page.get_by_role("button", name="Digits").click()
    # Add an alarm.
    page.locator("#btn-add-alarm").click()
    sync_api.expect(page.locator("#alarm-time")).to_be_focused()
    page.locator("#alarm-time").fill("06:45")
    page.locator("#alarm-label").fill("Work")
    page.get_by_role("button", name="Set alarm").click()
    card = page.locator(".alarm-card", has_text="Work")
    sync_api.expect(card.locator(".alarm-time")).to_have_text("06:45")
    sync_api.expect(card.locator(".facts")).to_contain_text("Weekdays")
    sync_api.expect(card.locator(".alarm-edit")).to_be_focused()
    (a,) = app.store.config.alarms
    assert (a["time"], a["label"], a["days"], a["on"], a["source"]["kind"]) == ("06:45", "Work", [0, 1, 2, 3, 4], True, "playlist")
    sync_api.expect(page.locator(".next-alarm")).to_contain_text(re.compile(r"Next alarm: \w+ 0?6:45.* · Work"))
    sync_api.expect(page.locator("#nav-next-alarm")).to_contain_text("6:45")
    # A second one, at weekends, playing the radio.
    page.locator("#btn-add-alarm").click()
    page.locator("#alarm-time").fill("09:30")
    page.locator(".alarm-form .days label", has_text="Mon").click()  # untick the weekdays
    for day in ["Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]:
        page.locator(".alarm-form .days label", has_text=day).click()
    page.locator("#alarm-source").select_option(label="Test FM")
    page.get_by_role("button", name="Set alarm").click()
    sync_api.expect(page.locator(".alarm-card")).to_have_count(2)
    weekend = page.locator(".alarm-card", has_text="09:30")
    sync_api.expect(weekend.locator(".facts")).to_contain_text("Weekends · Test FM")
    # Turn the first off: the switch keeps focus.
    switch = card.locator("input[type=checkbox]")
    switch.uncheck()
    page.wait_for_function("() => !S.lib.config.alarms[0].on")
    sync_api.expect(page.locator(f"#view input[data-key=alarm-{a['id']}]")).to_be_focused()
    assert app.store.config.alarms[0]["on"] is False
    # Edit the time; Escape cancels an edit.
    weekend.locator(".alarm-edit").click()
    page.keyboard.press("Escape")
    sync_api.expect(page.locator(".alarm-form")).to_have_count(0)
    weekend.locator(".alarm-edit").click()
    page.locator("#alarm-time").fill("10:15")
    page.get_by_role("button", name="Save alarm").click()
    sync_api.expect(page.locator(".alarm-card", has_text="10:15")).to_have_count(1)
    assert app.store.config.alarms[1]["time"] == "10:15"
    # Delete it.
    page.locator(".alarm-card", has_text="10:15").locator(".alarm-edit").click()
    page.get_by_role("button", name="Delete").click()
    sync_api.expect(page.locator(".alarm-card")).to_have_count(1)
    assert len(app.store.config.alarms) == 1
    # Settings points here now.
    open_settings(page, "alarm")
    page.locator("#btn-open-clock").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Clock")


def test_one_off_alarm_and_radio_schedule(page, player):
    app = player[0]
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-add-alarm").click()
    page.locator("#alarm-time").fill("23:59")
    sync_api.expect(page.locator("#alarm-date")).to_be_hidden()
    page.locator("#alarm-repeat").select_option("once")
    sync_api.expect(page.locator(".alarm-form .days")).to_be_hidden()
    page.locator("#alarm-date").fill("2099-01-02")
    page.get_by_role("button", name="Set alarm").click()
    sync_api.expect(page.locator(".alarm-card .facts")).to_contain_text("Once, ")
    (a,) = app.store.config.alarms
    assert (a["date"], a["days"], a["action"]) == ("2099-01-02", [], "alarm")
    # A one-off in the past isn't allowed.
    page.locator(".alarm-card .alarm-edit").click()
    page.locator("#alarm-date").fill("2001-01-01")
    page.get_by_role("button", name="Save alarm").click()
    sync_api.expect(page.locator(".alarm-form .form-msg")).to_have_text("That time has already gone by")
    page.keyboard.press("Escape")

    # The radio page's schedule: switches, kept apart from the alarms.
    page.locator(".nav-item[data-view=radio]").click()
    page.locator("#btn-add-switch").click()
    page.locator("#alarm-time").fill("17:00")
    page.locator("#alarm-label").fill("The news")
    page.locator("#alarm-source").select_option(label="Test FM")
    page.get_by_role("button", name="Add to schedule").click()
    sync_api.expect(page.locator(".schedule .alarm-card .name")).to_have_text("The news")
    sync_api.expect(page.locator(".schedule .alarm-card .facts")).to_have_text("Weekdays · Test FM")
    switch = app.store.config.alarms[1]
    assert (switch["action"], switch["time"], switch["source"]["kind"]) == ("switch", "17:00", "station")
    page.locator(".nav-item[data-view=clock]").click()
    sync_api.expect(page.locator(".alarm-card")).to_have_count(1)  # the switch isn't an alarm

    # A switch only changes what's already playing.
    station = page.evaluate("S.lib.stations[0].id")
    command = {"cmd": "switch", "kind": "station", "id": station, "name": "Test FM", "label": "The news"}
    app.remote_command(command)
    page.wait_for_timeout(2500)
    assert page.evaluate("S.mode") == "idle"
    pid = next(iter(app.library.playlists))
    app.remote_command({"cmd": "playlist", "id": pid})
    page.wait_for_function("() => !audio.paused && S.mode === 'track'", timeout=5000)
    app.remote_command(command)
    page.wait_for_function("() => S.mode === 'radio' && S.station.name === 'Test FM'", timeout=5000)
    sync_api.expect(page.locator(".toast").last).to_contain_text("Schedule: The news, switched to Test FM")


def ring(app, label="Wake up"):
    """Set an alarm off now, as the server does at its time."""
    from datetime import datetime
    now = datetime.now()
    pid = next(iter(app.library.playlists))
    app.store.config.alarms = [{"id": "0000000a", "on": True, "time": now.strftime("%H:%M"), "days": [now.weekday()],
                                "label": label, "source": {"kind": "playlist", "id": pid, "name": "Music"}}]
    app._alarm_fired = {}
    assert app.check_alarm(now)


def test_alarm_screen_snooze_and_stop(page, player):
    app = player[0]
    ring(app)
    screen = page.locator("#alarm-screen")
    sync_api.expect(screen).to_be_visible(timeout=5000)
    sync_api.expect(screen.locator("h2")).to_have_text("Wake up")
    sync_api.expect(screen).to_contain_text("Playing Music")
    sync_api.expect(page.locator("#btn-snooze")).to_be_focused()
    page.wait_for_function("() => !audio.paused")
    # Tab stays on the alarm screen.
    for _ in range(4):
        page.keyboard.press("Tab")
        assert page.evaluate("document.getElementById('alarm-screen').contains(document.activeElement)")
    page.locator("#btn-snooze").click()
    sync_api.expect(screen).to_be_hidden()
    page.wait_for_function("() => audio.paused")
    assert app.alarm_state()["snoozed_until"] > time.time() + 8 * 60
    sync_api.expect(page.locator(".toast").last).to_contain_text("Snoozed until")
    page.locator(".nav-item[data-view=clock]").click()
    sync_api.expect(page.locator(".next-alarm")).to_contain_text("Snoozed until")
    page.locator("#btn-cancel-snooze").click()
    page.wait_for_function("() => !S.lib.alarm_state.snoozed_until")
    assert app.alarm_state()["snoozed_until"] is None
    # Ringing again: Stop.
    ring(app, "Second")
    sync_api.expect(screen.locator("h2")).to_have_text("Second", timeout=5000)
    page.locator("#btn-stop-alarm").click()
    sync_api.expect(screen).to_be_hidden()
    page.wait_for_function("() => audio.paused && ALARM.timer === null && volMul.alarm === 1")
    assert app.alarm_state()["ringing"] is None
    # Keep playing: the alarm goes, the music doesn't.
    ring(app, "Third")
    sync_api.expect(screen.locator("h2")).to_have_text("Third", timeout=5000)
    page.wait_for_function("() => !audio.paused")
    page.keyboard.press("Escape")
    sync_api.expect(screen).to_be_hidden()
    page.wait_for_timeout(300)
    assert page.evaluate("!audio.paused && volMul.alarm === 1")
    assert app.alarm_state()["ringing"] is None


def test_snooze_from_the_phone(page, player):
    app = player[0]
    app.store.config.remote = True
    page.evaluate("loadState()")
    ring(app)
    sync_api.expect(page.locator("#alarm-screen")).to_be_visible(timeout=5000)
    app.remote_command({"cmd": "snooze"})
    sync_api.expect(page.locator("#alarm-screen")).to_be_hidden(timeout=5000)
    page.wait_for_function("() => audio.paused")
    assert app.alarm_state()["snoozed_until"]
    ring(app)
    sync_api.expect(page.locator("#alarm-screen")).to_be_visible(timeout=5000)
    app.remote_command({"cmd": "stop_alarm"})
    sync_api.expect(page.locator("#alarm-screen")).to_be_hidden(timeout=5000)
    assert app.alarm_state() == {"ringing": None, "snoozed_until": None}


def test_an_alarm_nobody_answers_stops_after_half_an_hour(page, player):
    app = player[0]
    ring(app)
    sync_api.expect(page.locator("#alarm-screen")).to_be_visible(timeout=5000)
    page.wait_for_function("() => !audio.paused")
    with app._lock:
        app._ringing["at"] -= app.RING_FOR + 1
    sync_api.expect(page.locator("#alarm-screen")).to_be_hidden(timeout=5000)
    page.wait_for_function("() => audio.paused && ALARM.seq === null")


def test_an_alarm_stopped_before_the_page_sees_it_stays_quiet(page, player):
    app = player[0]
    page.evaluate("checkInbox = async () => {}")  # hold the page's next look
    ring(app)
    app.stop_alarm()
    page.evaluate("alarmGoesOff(" + json.dumps(app.inbox()["alarm"]) + ", 0)")
    page.wait_for_timeout(500)
    assert page.evaluate("audio.paused && document.getElementById('alarm-screen').hidden")


def test_night_mode(page):
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-night").click()
    night = page.locator("#night")
    sync_api.expect(night).to_be_visible()
    sync_api.expect(night.locator(".digits .hm")).not_to_be_empty()
    page.keyboard.press("Space")
    sync_api.expect(night).to_be_hidden()
    sync_api.expect(page.locator("#btn-night")).to_be_focused()


def test_night_mode_left_before_full_screen_comes_on(page):
    # Full screen takes a moment to come on (slowed down here, so it's
    # always still on its way): a quick key or second click can beat it.
    page.evaluate("""() => {
      const real = Element.prototype.requestFullscreen;
      Element.prototype.requestFullscreen = function () {
        return new Promise((r) => setTimeout(r, 300)).then(() => real.call(this));
      };
    }""")
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-night").click()
    night = page.locator("#night")
    sync_api.expect(night).to_be_visible()
    page.keyboard.press("Space")
    sync_api.expect(night).to_be_hidden()
    sync_api.expect(page.locator("#btn-night")).to_be_focused()
    page.wait_for_timeout(600)  # full screen has come, and gone again
    assert page.evaluate("document.fullscreenElement") is None
    sync_api.expect(page.locator("#btn-night")).to_be_focused()


def test_night_mode_opened_again_before_full_screen_comes_on(page):
    # Left and opened again straight away: the one showing stays full screen.
    page.evaluate("""() => {
      const real = Element.prototype.requestFullscreen;
      Element.prototype.requestFullscreen = function () {
        return new Promise((r) => setTimeout(r, 300)).then(() => real.call(this));
      };
    }""")
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-night").click()
    night = page.locator("#night")
    sync_api.expect(night).to_be_visible()
    page.keyboard.press("Space")
    sync_api.expect(night).to_be_hidden()
    page.locator("#btn-night").click()
    page.wait_for_timeout(800)  # both full-screen requests have settled
    sync_api.expect(night).to_be_visible()
    assert page.evaluate("document.fullscreenElement && document.fullscreenElement.id") == "night"
    assert page.evaluate("SCREEN.wanted.has('night')")
    page.keyboard.press("Space")
    sync_api.expect(night).to_be_hidden()
    page.wait_for_function("() => document.fullscreenElement === null")
    sync_api.expect(page.locator("#btn-night")).to_be_focused()


# A stand-in for the screen wake lock that takes a while to say yes (so
# it can be left meanwhile), counting what's asked for and given back.
SLOW_WAKE_LOCK = """() => {
  window.wake = { asked: 0, released: 0 };
  Object.defineProperty(navigator, "wakeLock", { configurable: true, value: {
    request: () => {
      wake.asked += 1;
      const lock = { released: false, release() { this.released = true; wake.released += 1; return Promise.resolve(); } };
      return new Promise((r) => setTimeout(() => r(lock), 300));
    } } });
}"""


def test_night_mode_left_while_asking_to_keep_the_screen_on(page):
    page.evaluate(SLOW_WAKE_LOCK)
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-night").click()
    night = page.locator("#night")
    sync_api.expect(night).to_be_visible()
    page.keyboard.press("Space")
    sync_api.expect(night).to_be_hidden()
    page.wait_for_timeout(600)  # the lock has arrived after leaving
    assert page.evaluate("wake") == {"asked": 1, "released": 1}  # so the screen can sleep
    assert page.evaluate("SCREEN.lock") is None


def test_ambient_mode_closed_while_asking_to_keep_the_screen_on(page):
    page.evaluate(SLOW_WAKE_LOCK)
    page.locator("#btn-ambient").click()
    sync_api.expect(page.locator("#ambient")).to_be_visible()
    page.keyboard.press("Escape")
    sync_api.expect(page.locator("#ambient")).to_be_hidden()
    page.wait_for_timeout(600)
    assert page.evaluate("wake") == {"asked": 1, "released": 1}
    assert page.evaluate("SCREEN.lock") is None


def test_screen_kept_on_again_when_the_page_is_back(page):
    # The browser lets the lock go while the page is hidden (a locked
    # screen, say); night mode asks again when it's back.
    page.evaluate(SLOW_WAKE_LOCK)
    page.locator(".nav-item[data-view=clock]").click()
    page.locator("#btn-night").click()
    page.wait_for_function("() => SCREEN.lock !== null")
    page.evaluate("() => { SCREEN.lock.released = true; document.dispatchEvent(new Event('visibilitychange')); }")
    page.wait_for_function("() => SCREEN.lock && !SCREEN.lock.released")
    assert page.evaluate("wake.asked") == 2
    page.keyboard.press("Space")
    sync_api.expect(page.locator("#night")).to_be_hidden()
    assert page.evaluate("wake.released") == 1  # the one still held (the browser had the first)
    assert page.evaluate("SCREEN.lock") is None
    # Ambient mode and night mode share it: closing one keeps it for the other.
    page.evaluate("() => { keepScreenOn('night'); keepScreenOn('ambient'); }")
    page.wait_for_function("() => SCREEN.lock !== null")
    page.evaluate("letScreenSleep('ambient')")
    assert page.evaluate("SCREEN.lock !== null && !SCREEN.lock.released")
    page.evaluate("letScreenSleep('night')")
    assert page.evaluate("SCREEN.lock") is None


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a0b2e1a10000000049454e44ae426082")


class FakeDirectoryNet:
    def __init__(self):
        self.asked = []

    def __call__(self, url, user_agent, limit, **kw):
        self.asked.append(url)
        if url.startswith("https://logo.example/"):
            return PNG, "image/png"
        if url == "https://somafm.com/channels.json":
            return json.dumps({"channels": [{"id": "groovesalad", "title": "Groove Salad", "genre": "ambient",
                                             "description": "Ambient beats", "listeners": "9",
                                             "playlists": [{"format": "mp3", "url": "x"}]}]}).encode(), "application/json"
        if "/json/stations/byurl" in url and getattr(self, "byurl", False):
            return json.dumps([{"name": "Found", "url_resolved": "http://127.0.0.1:9/stream",
                                "favicon": "https://logo.example/found.png"}]).encode(), "application/json"
        if "/json/url/" in url or "/json/stations/byurl" in url:
            return b"[]", "application/json"
        jazz = "tag=jazz" in url
        items = [
            {"stationuuid": "11111111-1111", "name": "Jazz Cafe Radio", "url_resolved": "http://127.0.0.1:9/jazz",
             "favicon": "https://logo.example/jazz.png", "tags": "jazz,smooth", "country": "United Kingdom",
             "countrycode": "GB", "codec": "MP3", "bitrate": 128, "votes": 50},
        ] + ([] if jazz else [
            {"stationuuid": "22222222-2222", "name": "World News", "url_resolved": "http://127.0.0.1:9/news",
             "favicon": "", "tags": "news", "country": "Ireland", "codec": "AAC", "bitrate": 64, "votes": 40},
        ])
        return json.dumps(items).encode(), "application/json"


def test_find_stations(page, player):
    app = player[0]
    net = FakeDirectoryNet()
    app.directory = Directory(fetch=net, servers=["api.example"], public=lambda host: True)
    page.locator(".nav-item[data-view=discover]").click()
    sync_api.expect(page.locator("#globe")).to_be_visible()  # Discover opens on the globe
    page.get_by_role("button", name="List", exact=True).click()
    # Opens on the most popular stations, with genres to browse.
    results = page.locator("#finder-results .find-card")
    sync_api.expect(results).to_have_count(2)
    sync_api.expect(page.locator("#finder-results")).to_contain_text("The most popular stations in United States")
    assert "countrycode=US" in net.asked[0]  # this computer's country (en-US here)
    page.locator("#finder-country").select_option("")
    sync_api.expect(page.locator("#finder-results")).to_contain_text("The most popular stations right now")
    jazz = results.filter(has_text="Jazz Cafe Radio")
    sync_api.expect(jazz.locator(".facts")).to_have_text("United Kingdom · MP3 128 kbps")
    page.wait_for_function("() => { const i = document.querySelector('.find-card img.logo'); return i && i.naturalWidth === 1; }")
    sync_api.expect(results.filter(has_text="World News").locator(".glyph")).to_be_visible()
    sync_api.expect(page.locator("#finder-tags .chip", has_text="drum and bass")).to_be_visible()
    page.locator("#finder-tags .chip", has_text="jazz").click()
    sync_api.expect(results).to_have_count(1)
    assert "tag=jazz" in net.asked[-1]
    sync_api.expect(page.locator("#finder-tags .chip", has_text="jazz")).to_have_attribute("aria-pressed", "true")
    # SomaFM's own channels.
    page.locator("#finder-tags .chip.somafm").click()
    sync_api.expect(results).to_have_count(1)
    sync_api.expect(results.locator(".name")).to_have_text("SomaFM Groove Salad")
    sync_api.expect(page.locator("#finder-tags .chip", has_text="jazz")).to_have_attribute("aria-pressed", "false")
    page.locator("#finder-tags .chip", has_text="jazz").click()
    sync_api.expect(results).to_have_count(1)
    sync_api.expect(results.locator(".name")).to_have_text("Jazz Cafe Radio")
    # A search by name and country.
    page.locator("#finder-q").fill("cafe")
    page.locator("#finder-country").select_option("GB")
    page.locator("#finder-q").press("Enter")
    sync_api.expect(page.locator("#finder-results")).to_contain_text("“cafe”")
    asked = net.asked[-1]
    assert "name=cafe" in asked and "countrycode=GB" in asked
    # Listen before adding.
    jazz.get_by_role("button", name="Listen to Jazz Cafe Radio").click()
    page.wait_for_function("() => S.mode === 'radio' && S.station.url === 'http://127.0.0.1:9/jazz'")
    assert page.evaluate("S.station.name") == "Jazz Cafe Radio"
    deadline = time.monotonic() + 5
    while not any("/json/url/11111111-1111" in u for u in net.asked) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert any("/json/url/11111111-1111" in u for u in net.asked)
    # Add it to your stations.
    jazz.get_by_role("button", name="Add Jazz Cafe Radio to your stations").click()
    sync_api.expect(jazz.get_by_role("button", name="Jazz Cafe Radio is in your stations")).to_be_disabled()
    assert any(s["url"] == "http://127.0.0.1:9/jazz" and s["name"] == "Jazz Cafe Radio" for s in app.store.config.stations)
    sync_api.expect(page.locator("#finder-q")).to_have_value("cafe")  # still there after the redraw


def test_find_stations_offline(page):
    page.locator(".nav-item[data-view=discover]").click()
    page.get_by_role("button", name="List", exact=True).click()
    sync_api.expect(page.locator("#finder-results .errors")).to_contain_text("Couldn't reach the station directory")
    sync_api.expect(page.locator("#finder-tags .chip").first).to_have_text("SomaFM")


class ManyStationsNet(FakeDirectoryNet):
    """100 stations, paged; the first has a logo, the second a low bitrate."""

    def __call__(self, url, user_agent, limit):
        if "/json/stations/search" not in url:
            return super().__call__(url, user_agent, limit)
        self.asked.append(url)
        q = parse_qs(urlparse(url).query)
        start, count = int(q.get("offset", ["0"])[0]), int(q["limit"][0])
        items = [{"stationuuid": f"uuid-{n}", "name": f"Station {n}", "url_resolved": f"http://127.0.0.1:9/s{n}",
                  "favicon": "https://logo.example/s.png" if n == 0 else "", "tags": "pop", "country": "Ireland",
                  "countrycode": "IE", "codec": "UNKNOWN" if n == 2 else "MP3" if n == 3 else "AAC",
                  "bitrate": {1: 32, 2: 0, 3: 56}.get(n, 128), "votes": 100 - n}
                 for n in range(start, min(100, start + count))]
        return json.dumps(items).encode(), "application/json"


def test_logos_recently_played_and_more_results(page, player):
    app = player[0]
    net = ManyStationsNet()
    app.directory = Directory(fetch=net, servers=["api.example"], public=lambda host: True)
    page.locator(".nav-item[data-view=discover]").click()
    page.get_by_role("button", name="List", exact=True).click()
    results = page.locator("#finder-results .find-card")
    sync_api.expect(results).to_have_count(40)
    sync_api.expect(page.locator("#recent")).to_be_hidden()  # nothing played yet
    # A hint on thin-sounding streams only.
    sync_api.expect(results.filter(has_text="Station 1").first.locator(".low-q")).to_have_text("Low quality")
    sync_api.expect(results.filter(has_text="Station 3").first.locator(".low-q")).to_be_visible()  # MP3 56k
    sync_api.expect(page.locator("#finder-results .low-q")).to_have_count(2)  # not AAC at 128k
    sync_api.expect(results.filter(has_text="Station 2").first.locator(".facts")).to_have_text("Ireland")  # no "UNKNOWN"
    # Show more adds the next page below, and focus moves to it.
    page.locator("#btn-more").click()
    sync_api.expect(results).to_have_count(80)
    assert "offset=40" in net.asked[-1]
    sync_api.expect(results.nth(40).locator(".listen")).to_be_focused()
    page.locator("#btn-more").click()
    sync_api.expect(results).to_have_count(100)
    sync_api.expect(page.locator("#btn-more")).to_have_count(0)  # that's all of them
    # A new search while more were loading can still show more.
    page.evaluate("F.more = true; findStations({})")
    sync_api.expect(page.locator("#btn-more")).to_be_enabled()
    # Searches as you type, after a pause (one letter isn't enough).
    before = len(net.asked)
    page.locator("#finder-q").press_sequentially("s")
    page.wait_for_timeout(700)
    assert len(net.asked) == before
    page.locator("#finder-q").press_sequentially("ta")
    page.wait_for_function("() => F.q === 'sta' && !F.loading")
    assert "name=sta" in net.asked[-1]
    sync_api.expect(page.locator("#finder-q")).to_have_value("sta")
    # Listening puts it in Recently played, with its logo kept by the player.
    first = results.filter(has_text="Station 0").first
    first.get_by_role("button", name="Listen to Station 0").click()
    # The logo shows in the now-playing bar and the system's media panel;
    # live radio has no seek bar.
    sync_api.expect(page.locator("#now-art")).to_have_attribute("src", re.compile(r"/api/directory/logo\?u="))
    assert page.evaluate("navigator.mediaSession.metadata.artwork.length") == 1
    sync_api.expect(page.locator(".bar .seek")).to_be_hidden()
    sync_api.expect(page.locator("#finder-q")).to_have_value("sta")  # typing survived the update
    page.wait_for_function("() => (S.lib.recent_stations || []).length === 1")
    page.locator(".nav-item[data-view=radio]").click()
    recent = page.locator("#recent .recent-card")
    sync_api.expect(recent).to_have_count(1)
    sync_api.expect(recent.locator(".facts")).to_have_text("Not saved")
    sync_api.expect(recent.locator("img.logo")).to_have_attribute("src", re.compile(r"^/logo/[0-9a-f]{16}\.png$"))
    assert app.store.config.recent_stations[0]["url"] == "http://127.0.0.1:9/s0"
    # Record it straight from Recently played, without saving it first.
    from station_player.recorder import Recorder
    from test_recorder import FakeStream, Opener
    app.recorder = Recorder(player[2] / "rec", opener=Opener(FakeStream(b"x", live=True)))
    recent.get_by_role("button", name="Record Station 0").click()
    sync_api.expect(recent.get_by_role("button", name="Stop recording Station 0")).to_be_visible()
    sync_api.expect(recent).to_have_class(re.compile(r"\brec-on\b"))
    sync_api.expect(page.locator("#rec-status")).to_contain_text("Recording Station 0")
    recent.get_by_role("button", name="Stop recording Station 0").click()
    sync_api.expect(recent.get_by_role("button", name="Record Station 0")).to_be_visible()
    sync_api.expect(page.locator("#rec-status")).to_be_hidden()
    # Add it from Recently played: a saved station with the same logo.
    recent.get_by_role("button", name="Add Station 0 to your stations").click()
    card = page.locator(".card[data-url='http://127.0.0.1:9/s0']")
    sync_api.expect(card.locator("img.logo")).to_have_attribute("src", re.compile(r"^/logo/"))
    sync_api.expect(recent.locator(".facts")).to_have_text("In your stations")
    saved = next(s for s in app.store.config.stations if s["url"] == "http://127.0.0.1:9/s0")
    assert saved["logo"] == app.store.config.recent_stations[0]["logo"]
    # A saved station plays with its own logo; a track brings the seek bar back.
    card.get_by_role("button", name="Listen").click()
    sync_api.expect(page.locator("#now-art")).to_have_attribute("src", f"/logo/{saved['logo']}")
    page.locator("#nav-folders .nav-item").first.click()
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => S.mode === 'track'")
    sync_api.expect(page.locator(".bar .seek")).to_be_visible()
    # Clear forgets the list (the saved station keeps its logo).
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Clear Recently played").click()
    sync_api.expect(page.locator("#recent")).to_be_hidden()
    assert app.logos.has(saved["logo"])


def test_choose_find_and_remove_a_station_logo(page, player, tmp_path):
    app = player[0]
    app.logos.grace = 0
    net = FakeDirectoryNet()
    app.directory = Directory(fetch=net, servers=["api.example"], public=lambda host: True)
    page.locator(".nav-item[data-view=radio]").click()
    card = page.locator(".card[data-url='http://127.0.0.1:9/stream']")
    card.get_by_role("button", name="Edit Test FM").click()
    card.get_by_label("Station name").fill("Renamed FM")  # typed, not saved yet
    # Choose a picture from a file.
    picture = tmp_path / "logo.png"
    picture.write_bytes(PNG)
    card.locator(".logo-row input[type=file]").set_input_files(str(picture))
    # The form stays open, showing the new logo.
    sync_api.expect(card.locator(".logo-row img.logo")).to_have_attribute("src", re.compile(r"^/logo/"))
    assert app.store.config.stations[0]["logo"].endswith(".png")
    sync_api.expect(card.get_by_label("Station name")).to_have_value("Renamed FM")
    # Something that isn't a picture is refused.
    bad = tmp_path / "x.png"
    bad.write_bytes(b"<svg onload=alert(1)>")
    card.locator(".logo-row input[type=file]").set_input_files(str(bad))
    sync_api.expect(card.locator(".test-result")).to_contain_text("isn't a PNG")
    # The one Radio Browser has (none here: it says so), then no logo.
    card.get_by_role("button", name="Find logo").click()
    sync_api.expect(card.locator(".test-result")).to_contain_text("no logo")
    sync_api.expect(card.get_by_role("button", name="Find logo")).to_be_enabled()
    card.get_by_role("button", name="No logo").click()
    sync_api.expect(card.locator(".logo-row .glyph")).to_be_visible()
    assert "logo" not in app.store.config.stations[0]
    assert not any((app.store.home / "logos").glob("*.png"))  # nothing left over
    card.get_by_role("button", name="Cancel").click()
    sync_api.expect(card.locator(".card-top .glyph")).to_be_visible()
    # Find logos looks up every station without one.
    net.byurl = True
    page.locator("#btn-find-logos").click()
    sync_api.expect(card.locator(".card-top img.logo")).to_have_attribute("src", re.compile(r"^/logo/"))
    sync_api.expect(page.locator("#btn-find-logos")).to_have_count(0)  # every station has one now
    assert any("/json/stations/byurl" in u for u in net.asked)


def test_select_several_tracks_and_add_them_together(page, player):
    app = player[0]
    answer_prompts(page, "Mix")
    page.locator("#nav-folders .nav-item").first.click()
    page.wait_for_selector("#view tbody tr")
    rows = page.locator("#view tbody tr")
    bar = page.locator(".select-bar")
    # One click picks one track: no bar.
    rows.nth(0).click()
    sync_api.expect(bar).to_be_hidden()
    # A track taken out of the selection stays out.
    rows.nth(0).click(modifiers=["ControlOrMeta"])
    rows.nth(1).click(modifiers=["ControlOrMeta"])
    sync_api.expect(bar).to_be_hidden()
    rows.nth(0).click()
    # Shift-click picks a run, Cmd/Ctrl-click one more or one less.
    rows.nth(2).click(modifiers=["Shift"])
    sync_api.expect(bar.locator(".count")).to_have_text("3 tracks selected")
    sync_api.expect(bar).not_to_contain_text("null")
    rows.nth(1).click(modifiers=["ControlOrMeta"])
    sync_api.expect(bar.locator(".count")).to_have_text("2 tracks selected")
    sync_api.expect(page.locator("#view tbody tr.selected")).to_have_count(2)
    # Add them to a new playlist, in the playlist's order.
    bar.get_by_role("button", name="Add to playlist…").click()
    page.locator("#track-menu button", has_text="New playlist…").click()
    page.wait_for_function("() => S.lib.playlists.some((p) => p.kind === 'mine' && p.count === 2)")
    mix = next(p for p in app.my_summaries() if p["name"] == "Mix")
    assert [t["name"] for t in app.playlist_detail(mix["id"])["tracks"]] == ["One", "Three"]
    # The ⋯ menu on a selected track acts on them all; Escape clears.
    rows.nth(3).click(modifiers=["ControlOrMeta"])
    open_menu(page, 3)
    sync_api.expect(page.locator("#track-menu")).to_have_attribute("aria-label", "3 tracks selected")
    page.locator("#track-menu button", has_text="Add 3 tracks to a playlist…").click()
    page.locator("#track-menu button", has_text="Mix").click()
    sync_api.expect(page.locator("#nav-mine .count")).to_have_text("5")
    page.keyboard.press("Escape")
    rows.nth(3).focus()
    page.keyboard.press("Escape")
    sync_api.expect(bar).to_be_hidden()
    # Cmd/Ctrl+Space picks a track without starting or stopping playback.
    rows.nth(0).focus()
    page.keyboard.press("ControlOrMeta+Space")
    assert page.evaluate("S.mode") == "idle"
    page.keyboard.press("Escape")
    # Keyboard: Shift+arrows select a run; Cmd/Ctrl+A all; play them next.
    rows.nth(0).focus()
    page.keyboard.press("Shift+ArrowDown")
    sync_api.expect(bar.locator(".count")).to_have_text("2 tracks selected")
    page.keyboard.press("ControlOrMeta+a")
    sync_api.expect(bar.locator(".count")).to_have_text("4 tracks selected")
    bar.get_by_role("button", name="Add to queue").click()
    page.wait_for_function("() => S.mode === 'track' && S.upNext.length === 3")
    # In my playlist, several go at once.
    page.locator("#nav-mine .nav-item", has_text="Mix").click()
    page.wait_for_function("() => document.querySelectorAll('#view tbody tr').length === 5")
    rows.nth(0).click()
    rows.nth(1).click(modifiers=["Shift"])
    bar.get_by_role("button", name="Remove").click()
    page.wait_for_function("() => document.querySelectorAll('#view tbody tr').length === 3")
    assert row_names(page) == ["One", "Three", "Quiet"]


def test_add_a_recording_to_a_playlist(page, player):
    from station_player.recorder import Recorder
    from test_recorder import FakeStream, Opener

    app, _, tmp = player
    app.recorder = Recorder(tmp / "rec", opener=Opener(FakeStream(b"", ctype="audio/wav")))
    (tmp / "rec").mkdir()
    tone(tmp / "rec" / "Old FM 2026-10-01 07.30.wav", 1.0, 0.3)
    app.create_playlist("Shows", [])
    page.reload()
    page.locator(".nav-item[data-view=recordings]").click()
    add = page.get_by_role("button", name=re.compile(r"^Add Old FM .* to a playlist$"))
    add.click()
    page.locator("#track-menu button", has_text="Shows").click()
    sync_api.expect(page.locator("#nav-mine .count")).to_have_text("1")
    shows = next(p for p in app.my_summaries() if p["name"] == "Shows")
    assert [t["name"] for t in app.playlist_detail(shows["id"])["tracks"]][0].startswith("Old FM")
    sync_api.expect(add).to_be_focused()  # back where it was


def test_tag_stations_and_filter_by_tag(page, player):
    app = player[0]
    app.store.config.stations.append({"name": "Second FM", "url": "http://127.0.0.1:9/two", "tags": ["soul"]})
    page.evaluate("loadState()")
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Edit Test FM").click()
    card = page.locator(".card", has=page.locator("form.edit"))
    # A tag used on another station is one click away.
    card.get_by_role("button", name="Add the tag soul").click()
    sync_api.expect(card.get_by_label("Tags")).to_have_value("soul")
    card.get_by_label("Tags").fill("soul, Late night, SOUL")
    card.get_by_role("button", name="Save", exact=True).click()
    sync_api.expect(page.locator(".toast").last).to_contain_text("Saved Test FM")
    assert app.store.config.stations[0]["tags"] == ["soul", "Late night"]
    chips = page.locator("#station-tags .chip")
    sync_api.expect(chips).to_have_text(["All", "Late night (1)", "soul (2)"])
    chips.filter(has_text="Late night").click()
    sync_api.expect(page.locator(".cards .card:visible")).to_have_count(1)
    sync_api.expect(page.locator("#station-tags [data-tag='Late night']")).to_be_focused()
    # The filter is remembered, and a tag on a card picks it too.
    page.reload()
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(page.locator(".cards .card:visible")).to_have_count(1)
    page.locator("#station-tags .chip", has_text="All").click()
    sync_api.expect(page.locator(".cards .card:visible")).to_have_count(2)
    page.locator(".card .tag", has_text="soul").first.click()
    sync_api.expect(page.locator(".cards .card:visible")).to_have_count(2)
    sync_api.expect(page.locator("#station-tags [data-tag=soul]")).to_have_attribute("aria-pressed", "true")


def test_desktop_icon_station_plays_before_the_library_is_read(browser, player):
    app, url, _ = player
    app.start_station("http://127.0.0.1:9/stream", hold=True)
    app.remote_commands[0]["at"] = 0  # the library took a long time to read
    original = app.state
    app.state = lambda: {**original(), "scanning": True}
    ctx = browser.new_context()
    pg = ctx.new_page()
    try:
        pg.goto(url)
        pg.wait_for_function("() => S.mode === 'radio' && S.station && S.station.name === 'Test FM'")
        app.state = original
        pg.wait_for_function("() => S.view.type === 'radio'")
        assert pg.evaluate("S.mode") == "radio"  # resuming the last session didn't replace it
    finally:
        ctx.close()


def test_tag_filter_keeps_what_you_typed(page, player):
    app = player[0]
    app.store.config.stations.append({"name": "Second FM", "url": "http://127.0.0.1:9/two", "tags": ["soul"]})
    page.evaluate("loadState()")
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Edit Test FM").click()
    card = page.locator(".card", has=page.locator("form.edit"))
    card.get_by_label("Name").fill("Typed FM")
    page.locator("#station-tags .chip", has_text="soul").click()
    sync_api.expect(page.locator(".card", has=page.locator("form.edit")).get_by_label("Name")).to_have_value("Typed FM")


def test_put_a_station_on_the_desktop(page, player):
    app = player[0]
    made = []

    class Icons:
        def status(self):
            return {"supported": True, "platform": "mac", "shortcut": False, "login": False}

        def station_shortcut(self, name, url, icons, logo=None):
            made.append(name)
            return Path("/Users/x/Desktop") / f"{name}.app"

    app.desktop = Icons()
    page.evaluate("loadState()")
    page.locator(".nav-item[data-view=radio]").click()
    page.get_by_role("button", name="Edit Test FM").click()
    page.get_by_role("button", name="Put on desktop").click()
    sync_api.expect(page.locator(".toast").last).to_contain_text("Test FM is on your desktop")
    assert made == ["Test FM"]


def test_help_page(page):
    page.locator(".nav-item[data-view=help]").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Help")
    page.locator(".help-toc .chip", has_text="Tagging stations").click()
    sync_api.expect(page.locator("#help-tags h2")).to_be_focused()
    # The other two apps: open them (their station-…://open links), and
    # the docs site's "Which app do I need?" in the browser.
    apps = page.locator("#help-apps")
    sync_api.expect(apps.get_by_role("link", name="Open Station Studio")).to_have_attribute("href", "station-studio://open")
    sync_api.expect(apps.get_by_role("link", name="Open Station Server")).to_have_attribute("href", "station-server://open")
    docs = apps.get_by_role("link", name="Which app do I need?")
    sync_api.expect(docs).to_have_attribute("href", "https://raby.github.io/station-studio/which-app/")
    sync_api.expect(docs).to_have_attribute("target", "_blank")
    # Radio: Go to Stations, and for station makers, the docs site's page
    # on getting a station into Station Player (there in this repository).
    radio = page.locator("#help-radio")
    sync_api.expect(radio.get_by_role("button", name="Go to Stations")).to_be_visible()
    yours = radio.get_by_role("link", name="Get your station in")
    sync_api.expect(yours).to_have_attribute("href", "https://raby.github.io/station-studio/player/your-station/")
    sync_api.expect(yours).to_have_attribute("target", "_blank")
    docs_dir = Path(__file__).resolve().parents[2] / "docs"
    if docs_dir.is_dir():
        assert (docs_dir / "player" / "your-station.md").is_file()
    # Report a problem: a new issue with this copy's version filled in.
    report = page.locator("#help-report").get_by_role("link", name="Report a problem")
    href = report.get_attribute("href")
    assert href.startswith("https://github.com/raby/station-studio/issues/new?")
    from urllib.parse import parse_qs, urlsplit
    from station_player import __version__
    assert f"Station Player {__version__}" in parse_qs(urlsplit(href).query)["body"][0]
    sync_api.expect(report).to_have_attribute("target", "_blank")
    sync_api.expect(page.locator("#help-report")).to_contain_text(f"The report says: Station Player {__version__}")
    page.locator("#help-radio").get_by_role("button", name="Go to Stations").click()
    sync_api.expect(page.locator("#view h1")).to_have_text("Radio")


def test_dock_menu_play_pause(page, player):
    page.locator("#view tbody tr").first.dblclick()
    page.wait_for_function("() => S.mode === 'track' && !audio.paused")
    page.evaluate("runLaunch('toggle')")
    page.wait_for_function("() => audio.paused")
    # A window opened from the menu acts once it's up, and tidies its address.
    page.goto(player[1] + "?do=toggle")
    page.wait_for_function("() => S.mode === 'track' && !audio.paused", timeout=10000)
    assert page.evaluate("location.search") == ""
    manifest = json.loads((Path(__file__).parents[1] / "station_player/static/manifest.webmanifest").read_text())
    assert [s["url"] for s in manifest["shortcuts"]] == ["/?do=toggle", "/?do=next"]


def test_downloaded_app_shows_how_to_update_it(page, player):
    app = player[0]
    app.desktop.bundled = True
    app.latest_version = "99.0.0"
    page.reload()
    note = page.locator("#update")
    note.wait_for(state="visible")
    sync_api.expect(note.get_by_role("button", name="Update now")).to_be_visible()
    # The installer made its shortcuts, so Settings doesn't offer to.
    open_settings(page, "general")
    sync_api.expect(page.locator("#update-settings")).to_contain_text("checks it's the genuine file")
    sync_api.expect(page.locator("#view")).to_contain_text("Start Station Player in the background")
    sync_api.expect(page.get_by_text("Add Station Player to")).to_have_count(0)


# ---- the car page (player/car/, published on GitHub Pages) -------------------------

CAR_DIR = Path(__file__).parents[1] / "car"


@pytest.fixture
def car_site(tmp_path):
    """The car page, plus a "station" that fails its first request (a
    dropped signal) and then plays."""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    sound = tone(tmp_path / "radio" / "tone.wav", 30.0, 0.3).read_bytes()
    hits = {"flaky": 0}

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name = self.path.split("?")[0].lstrip("/")
            if name in ("good.wav", "flaky.wav"):
                if name == "flaky.wav":
                    hits["flaky"] += 1
                    if hits["flaky"] == 1:
                        self.send_error(503)
                        return
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(sound)))
                self.end_headers()
                self.wfile.write(sound)
                return
            super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(CAR_DIR)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/", hits
    server.shutdown()
    server.server_close()


def test_car_page_plays_the_players_stations(browser, player, car_site):
    app = player[0]
    base, hits = car_site
    app.store.config.stations = [
        {"name": "Good FM", "url": base + "good.wav", "tags": ["jazz"]},
        {"name": "Flaky Radio", "url": base + "flaky.wav"},
        {"name": "Third", "url": base + "good.wav?3", "tags": ["jazz"]},
    ]
    link = app.car_link()
    assert link.startswith("https://raby.github.io/station-studio/car/#s=")
    ctx = browser.new_context()
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "index.html" + link[link.index("#"):])
    tiles = page.locator(".station")
    sync_api.expect(tiles).to_have_count(3)
    assert tiles.all_inner_texts()[0].endswith("Good FM")

    tiles.nth(0).click()
    sync_api.expect(page.locator("#now-status")).to_have_text("Playing", timeout=10000)
    sync_api.expect(page.locator("#now-name")).to_have_text("Good FM")
    assert page.evaluate("navigator.mediaSession.metadata.title") == "Good FM"

    # Next (the steering wheel's skip) goes to Flaky Radio, whose first
    # try fails: it reconnects by itself.
    page.locator("#btn-next").click()
    sync_api.expect(page.locator("#now-name")).to_have_text("Flaky Radio")
    sync_api.expect(page.locator("#now-status")).to_have_text("Playing", timeout=15000)
    assert hits["flaky"] >= 2

    # Tags filter the stations, and skipping stays within them.
    page.locator(".tag", has_text="jazz").click()
    sync_api.expect(tiles).to_have_count(2)
    page.locator(".station", has_text="Third").click()
    page.locator("#btn-next").click()
    sync_api.expect(page.locator("#now-name")).to_have_text("Good FM")

    # Paused and resumed from outside the page (an iPhone handing the sound
    # over to the car): the big button still shows Stop while it plays.
    page.evaluate("audio.pause()")
    sync_api.expect(page.locator("#btn-play")).to_have_attribute("aria-label", "Play")
    page.evaluate("audio.play()")
    sync_api.expect(page.locator("#btn-play")).to_have_attribute("aria-label", "Stop")

    page.locator("#btn-play").click()  # stop
    page.wait_for_function("() => audio.paused && !audio.getAttribute('src')")
    sync_api.expect(page.locator("#btn-play")).to_have_attribute("aria-label", "Play")

    # Opened again without the link (a home-screen icon that lost it), it
    # still has the stations, the tag and the last station.
    page.goto(base + "index.html")
    sync_api.expect(tiles).to_have_count(2)
    sync_api.expect(page.locator("#now-name")).to_have_text("Good FM")
    ctx.close()
    assert not errors, errors


def test_car_page_without_stations_says_how_to_get_them(browser, car_site):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(car_site[0] + "index.html")
    sync_api.expect(page.locator("#empty")).to_be_visible()
    assert page.locator("#btn-play").is_disabled()
    ctx.close()


def test_settings_in_the_car(page, player):
    app = player[0]
    app.store.config.stations = [{"name": "Old Radio", "url": "http://example.com/live"},
                                 {"name": "New Radio", "url": "https://example.com/live"}]
    open_settings(page, "car")
    sync_api.expect(page.locator("#view h2")).to_have_text("In the car")
    img = page.locator(".car-box img")
    page.wait_for_function("() => document.querySelector('.car-box img').naturalWidth > 0")
    assert img.get_attribute("src").startswith("/api/car/qr.svg")
    sync_api.expect(page.locator("#btn-car-copy")).to_be_enabled()
    sync_api.expect(page.locator("#view")).to_contain_text("Old Radio has only an http:// link")


def test_alarm_greeting_follows_the_time_of_day(page):
    def at(h, m=0):
        return page.evaluate(f"alarmGreeting(new Date(2026, 0, 1, {h}, {m}))")

    assert [at(7), at(12, 30), at(18, 25), at(23, 30), at(4)] == [
        "Good morning", "Good afternoon", "Good evening", "Hello", "Hello"]
    # Home's own greeting stays its own (the two once shared a name, so Home said Hello late at night)
    def home(h):
        return page.evaluate(f"greeting(new Date(2026, 0, 1, {h}))")

    assert [home(2), home(9), home(23)] == ["Good night", "Good morning", "Good evening"]


class GlobeNet(FakeDirectoryNet):
    """Stations with positions: three worldwide, one more in Great Britain,
    and news and talk ones."""

    def __call__(self, url, user_agent, limit):
        if "/json/stations/search" not in url:
            return super().__call__(url, user_agent, limit)
        self.asked.append(url)
        q = parse_qs(urlparse(url).query)

        def st(name, lat, lon, cc, votes, tags="pop"):
            return {"stationuuid": f"uuid-{name}", "name": name, "url_resolved": f"http://127.0.0.1:9/{name.replace(' ', '')}",
                    "favicon": "", "tags": tags, "countrycode": cc, "codec": "MP3", "bitrate": 128, "votes": votes,
                    "geo_lat": lat, "geo_long": lon}
        tag, cc = q.get("tag", [""])[0], q.get("countrycode", [""])[0]
        if q.get("name"):  # the shipped hand-picked sport stations, looked up: none here
            items = []
        elif tag == "news":
            items = [st("World Service", 51.52, -0.14, "GB", 90, "news")]
        elif tag == "talk":
            items = [st("Talk Tokyo", 35.7, 139.7, "JP", 30, "talk")]
        elif tag == "football":
            items = [st("Football Live", 53.4, -2.98, "GB", 40, "football")]
        elif tag in ("sport", "sports", "soccer", "deportes", "esportes", "cricket", "racing"):
            items = []
        elif cc == "GB":
            items = [st("Manchester FM", 53.48, -2.24, "GB", 20), st("London FM", 51.5, -0.12, "GB", 80)]
        else:
            items = [st("London FM", 51.5, -0.12, "GB", 80), st("Tokyo FM", 35.68, 139.69, "JP", 70),
                     st("New York FM", 40.71, -74.0, "US", 60), {"name": "Nowhere", "url_resolved": "http://127.0.0.1:9/x"}]
        return json.dumps(items).encode(), "application/json"


def test_globe(page, player):
    app = player[0]
    net = GlobeNet()
    app.directory = Directory(fetch=net, servers=["api.example"], public=lambda host: True)
    page.locator(".nav-item[data-view=discover]").click()
    sync_api.expect(page.get_by_role("button", name="Globe", exact=True)).to_have_attribute("aria-pressed", "true")
    page.locator("#globe").focus()
    sync_api.expect(page.locator("#finder-tags")).to_be_hidden()
    status = page.locator("#globe-status")
    sync_api.expect(status).to_have_text("3 stations on the globe")
    assert any("has_geo_info=true" in u and "countrycode" not in u for u in net.asked)
    # Starts over home (en-US here), turning by itself.
    lon = page.evaluate("G.lon")
    assert -125 < lon < -60
    page.wait_for_function(f"() => G.lon !== {lon}")
    # Tap a dot: it plays, and comes first in the list.
    page.evaluate("globeStop(); G.lon = 0; G.lat = 50; G.zoom = 2; globeDraw()")
    spot = page.evaluate("""() => {
        const cv = $('#globe'), v = globeView(cv), [x, y] = v.at(-0.12, 51.5), dpr = window.devicePixelRatio || 1;
        return [x / dpr, y / dpr];
    }""")
    # Hovering names a dot.
    box = page.locator("#globe").bounding_box()
    page.mouse.move(box["x"] + spot[0], box["y"] + spot[1])
    page.wait_for_function("() => G.hover && G.hover.name === 'London FM'")
    # Tap a dot: it shows what it is, first in the list, without playing.
    page.locator("#globe").click(position={"x": spot[0], "y": spot[1]})
    first = page.locator("#globe-list .find-card").first
    sync_api.expect(first.locator(".name")).to_have_text("London FM")
    sync_api.expect(first).to_have_class(re.compile(r"\bpicked\b"))
    page.wait_for_timeout(300)
    assert page.evaluate("S.mode !== 'radio' || !S.station || S.station.name !== 'London FM'")
    # Tapped again, it plays.
    page.locator("#globe").click(position={"x": spot[0], "y": spot[1]})
    page.wait_for_function("() => S.mode === 'radio' && S.station.name === 'London FM'")
    sync_api.expect(page.locator("#globe-list .find-card").first.locator(".name")).to_have_text("London FM")
    # Zoomed in, it finds more in the country in the middle.
    page.locator("#globe").focus()
    page.keyboard.press("+")
    sync_api.expect(status).to_have_text("4 stations on the globe")
    assert page.evaluate("G.zoom") == 3
    assert any("countrycode=GB" in u for u in net.asked)
    sync_api.expect(page.locator("#globe-list")).to_contain_text("Manchester FM")
    page.keyboard.press("ArrowLeft")
    assert page.evaluate("G.lon") == -4
    # News and talk only.
    page.get_by_role("button", name="News", exact=True).click()
    sync_api.expect(status).to_have_text("2 news and talk stations on the globe")
    assert any("tag=talk" in u for u in net.asked)
    sync_api.expect(page.locator("#globe-genre")).to_be_hidden()
    # Sport only.
    page.get_by_role("button", name="Sport", exact=True).click()
    sync_api.expect(status).to_have_text("1 sport station on the globe")
    assert any("tag=football" in u for u in net.asked)
    sync_api.expect(page.locator("#globe-genre")).to_be_hidden()
    # Music: any (no talk), or one genre.
    page.get_by_role("button", name="Music", exact=True).click()
    sync_api.expect(status).to_have_text("3 music stations on the globe")
    sync_api.expect(page.get_by_role("button", name="News", exact=True)).to_have_attribute("aria-pressed", "false")
    page.locator("#globe-genre").select_option("jazz")
    sync_api.expect(status).to_have_text("3 jazz stations on the globe")
    assert "tag=jazz" in net.asked[-1]
    assert page.evaluate("localStorage.getItem('sp.globe-genre')") == "jazz"
    # The list comes back, and searching shows it too.
    page.get_by_role("button", name="List", exact=True).click()
    sync_api.expect(page.locator("#finder-tags")).to_be_visible()
    sync_api.expect(page.locator("#globe")).to_have_count(0)
    page.get_by_role("button", name="Globe", exact=True).click()
    page.locator("#finder-q").fill("fm")
    page.locator("#finder-q").press("Enter")
    sync_api.expect(page.locator("#finder-results")).to_be_visible()
    sync_api.expect(page.get_by_role("button", name="List", exact=True)).to_have_attribute("aria-pressed", "true")


def test_plain_player_hides_the_studio_tools(page, player):
    app = player[0]
    app.store.config.studio = False  # a new install without station-studio
    page.reload()
    page.wait_for_selector("#view tbody tr")
    assert page.evaluate("document.body.classList.contains('public')")
    for hidden in (".studio-badge", ".nav-item[data-view=recordings]", "#nav-itunes"):
        sync_api.expect(page.locator(hidden)).to_be_hidden()
    sync_api.expect(page.locator(".nav-item[data-view=folders], #nav-folders")).to_be_visible()  # your own music stays
    page.locator(".nav-item[data-view=radio]").click()
    sync_api.expect(page.locator(".card[data-url] .listen").first).to_be_visible()
    sync_api.expect(page.locator(".rec-btn").first).to_be_hidden()
    page.locator(".nav-item[data-view=settings]").click()
    sync_api.expect(page.locator("#tab-log")).to_have_count(0)
    page.locator(".nav-item[data-view=help]").click()
    sync_api.expect(page.locator("#help-record")).to_have_count(0)
    sync_api.expect(page.locator("#help-studio")).to_be_visible()
    # Turned on in Settings › General, everything is back.
    open_settings(page, "general")
    page.get_by_label("Show the studio tools").check()
    sync_api.expect(page.locator(".nav-item[data-view=recordings]")).to_be_visible()
    sync_api.expect(page.locator(".studio-badge")).to_have_text("Studio")
    sync_api.expect(page.locator("#tab-log")).to_be_visible()
    assert app.store.config.studio is True
    # ...and off again from the Recordings page, it goes to the radio.
    page.locator(".nav-item[data-view=recordings]").click()
    page.evaluate("api('/api/settings', { studio: false }).then(loadState).then(renderView)")
    sync_api.expect(page.locator(".view-head h1, .radio-head h1").first).to_be_visible()
    page.wait_for_function("() => S.view.type === 'radio'")


# ---- settings kept with the player, not the browser -------------------------
# Each browser context has its own storage, as the Mac window and a
# browser tab do, and a new one is browser data cleared.

def _open(browser, url, local=None):
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    if local:
        pg.add_init_script("(() => { if (!sessionStorage.getItem('seeded')) { "
                           + "".join(f"localStorage.setItem('sp.{k}', {json.dumps(v)});" for k, v in local.items())
                           + " sessionStorage.setItem('seeded', '1'); } })()")
    pg.goto(url)
    pg.wait_for_function("() => S.lib && launch.ready")
    return ctx, pg, errors


def test_settings_are_kept_in_the_players_settings_file(page, player):
    app = player[0]
    open_settings(page, "playback")
    page.locator("#crossfade").focus()
    for _ in range(3):
        page.keyboard.press("ArrowRight")
    page.get_by_label("Even out the volume between tracks").check()
    open_settings(page, "general")
    page.locator("#start-page").select_option("home")
    page.locator("#btn-shuffle").click()
    page.locator("#btn-repeat").click()
    page.locator(".nav-item[data-view=clock]").click()
    page.get_by_role("button", name="Clock face").click()
    want = {"crossfade": 3, "levelling": True, "start_page": "home",
            "shuffle": True, "repeat": "all", "clock_face": "analogue"}
    deadline = time.time() + 5
    while app.prefs() != want and time.time() < deadline:
        time.sleep(0.05)
    assert app.prefs() == want
    saved = json.loads((player[2] / "home" / "config.json").read_text())
    assert saved["prefs"] == want


def test_another_window_has_the_same_settings(browser, player):
    """The Mac window and a browser tab (or a browser whose data was
    cleared) start with the settings the player keeps."""
    app, url, _ = player
    app.set_prefs({"crossfade": 5, "levelling": True, "start_page": "home",
                   "shuffle": True, "repeat": "one", "clock_face": "analogue"})
    ctx, pg, errors = _open(browser, url)
    try:
        assert pg.evaluate("S.view.type") == "home"  # its start page
        assert pg.evaluate("[X.secs, L.on, S.shuffle, S.repeat, C.face]") == [5, True, True, "one", "analogue"]
        assert pg.locator("#btn-shuffle").get_attribute("aria-pressed") == "true"
        # This browser's copy follows the player's.
        assert pg.evaluate("localStorage.getItem('sp.repeat')") == "one"
    finally:
        ctx.close()
    assert not errors, errors


def test_a_window_catches_up_when_it_comes_back(browser, player):
    app, url, _ = player
    ctx_a, a, errors_a = _open(browser, url)
    ctx_b, b, errors_b = _open(browser, url)
    try:
        a.locator("#btn-shuffle").click()
        open_settings(a, "playback")
        a.locator("#crossfade").focus()
        a.keyboard.press("ArrowRight")
        deadline = time.time() + 5
        while app.prefs() != {"shuffle": True, "crossfade": 1} and time.time() < deadline:
            time.sleep(0.05)
        assert b.evaluate("[S.shuffle, X.secs]") == [False, 0]
        b.evaluate("window.dispatchEvent(new Event('focus'))")
        b.wait_for_function("() => S.shuffle && X.secs === 1")
        assert b.locator("#btn-shuffle").get_attribute("aria-pressed") == "true"
    finally:
        ctx_a.close()
        ctx_b.close()
    assert not errors_a and not errors_b, errors_a + errors_b


def test_settings_from_before_move_into_the_settings_file_once(browser, player):
    """Settings from an older version, kept in a browser only, move to the
    player's settings file; a second window's older ones don't overwrite
    them, and what that file didn't have yet is filled in."""
    app, url, _ = player
    ctx_a, a, errors_a = _open(browser, url, {"crossfade": "4", "shuffle": "1", "clock-face": "analogue"})
    try:
        assert app.prefs() == {"crossfade": 4, "shuffle": True, "clock_face": "analogue"}
        assert a.evaluate("[X.secs, S.shuffle, C.face]") == [4, True, "analogue"]
    finally:
        ctx_a.close()
    ctx_b, b, errors_b = _open(browser, url, {"crossfade": "9", "repeat": "all"})
    try:
        assert app.prefs() == {"crossfade": 4, "shuffle": True, "clock_face": "analogue", "repeat": "all"}
        assert b.evaluate("[X.secs, S.shuffle, S.repeat]") == [4, True, "all"]
    finally:
        ctx_b.close()
    assert not errors_a and not errors_b, errors_a + errors_b


def test_quick_changes_keep_the_last_one(page, player):
    """A dragged slider or a double-click sends changes faster than they
    save. They go one after another, merged, so the file ends with the
    last one (the player answers requests side by side, so two in flight
    could land in the wrong order)."""
    app = player[0]
    posts = []
    page.on("request", lambda r: posts.append(r) if r.method == "POST" and r.url.endswith("/api/prefs") else None)
    page.evaluate("""async () => {
      for (let s = 1; s <= 12; s++) setCrossfade(s);
      setShuffle(true); setShuffle(false); setShuffle(true);
      await prefSaves;
    }""")
    assert app.prefs() == {"crossfade": 12, "shuffle": True}
    assert len(posts) < 15  # merged, not one each


def test_catching_up_waits_for_this_windows_own_changes(page, player):
    """Coming back to a window just after changing something there: the
    catch-up reads after the change is saved, so it doesn't undo it."""
    app = player[0]
    page.evaluate("""() => {
      const real = api;
      api = (path, body, opts) => body
        ? new Promise((r) => setTimeout(r, 400)).then(() => real(path, body, opts))
        : real(path, body, opts);
    }""")
    page.locator("#btn-shuffle").click()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => !catchingUp", polling=50)
    page.wait_for_timeout(200)
    assert page.evaluate("S.shuffle") is True
    assert app.prefs()["shuffle"] is True


def test_catching_up_leaves_something_being_typed(page, player):
    """Settings showing with a folder's path half-typed: a change from
    another window still applies, but the page isn't redrawn under the
    typing."""
    app = player[0]
    open_settings(page, "music")
    page.get_by_text("Type or paste a path instead").click()
    field = page.get_by_label("Path to a folder of music", exact=True)
    field.fill("/Users/me/Mus")
    app.set_prefs({"crossfade": 7})
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => X.secs === 7")
    page.wait_for_timeout(100)
    assert field.input_value() == "/Users/me/Mus"
    # With nothing typed, the page shows the change.
    open_settings(page, "playback")
    app.set_prefs({"crossfade": 2})
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => document.querySelector('output[for=crossfade]').textContent === '2 s'")



def test_a_change_just_before_closing_is_kept(browser, player):
    """Closing the window straight after a change (shuffle, then quit):
    the save carries on, so the settings file has it next time."""
    app, url, _ = player
    ctx, pg, errors = _open(browser, url)
    # The first save is slow, so the second is still waiting behind it
    # when the window closes.
    real, calls = app.set_prefs, []

    def slow_first(changes):
        calls.append(changes)
        if len(calls) == 1:
            time.sleep(0.4)
        return real(changes)

    app.set_prefs = slow_first
    pg.evaluate("setCrossfade(3); setShuffle(true)")
    pg.wait_for_timeout(50)  # the first is on its way
    pg.close(run_before_unload=False)
    ctx.close()
    deadline = time.time() + 5
    while app.prefs() != {"crossfade": 3, "shuffle": True} and time.time() < deadline:
        time.sleep(0.05)
    assert app.prefs() == {"crossfade": 3, "shuffle": True}
    assert not errors, errors


def _failing_saves(app):
    """The settings file can't be written until the returned function is
    called (a full disk, the player quitting)."""
    real = app.set_prefs

    def fail(changes):
        raise OSError("disk full")

    app.set_prefs = fail
    return lambda: setattr(app, "set_prefs", real)


def test_a_failed_save_is_kept_and_tried_again(page, player):
    """The window keeps its change through a catch-up (which would
    otherwise read the file's older value back), and it's saved once
    the player can."""
    app = player[0]
    app.set_prefs({"shuffle": False})
    restore = _failing_saves(app)
    page.locator("#btn-shuffle").click()
    sync_api.expect(page.locator(".toast.error").last).to_contain_text("Couldn't keep that setting")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => !catchingUp", polling=50)
    page.wait_for_timeout(100)
    assert page.evaluate("S.shuffle") is True
    assert app.prefs()["shuffle"] is False
    restore()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    deadline = time.time() + 5
    while app.prefs()["shuffle"] is not True and time.time() < deadline:
        time.sleep(0.05)
    assert app.prefs()["shuffle"] is True
    # The window unmarks it when the save's answer arrives, which can be
    # just after the file's written: wait for that, not just the file.
    page.wait_for_function("() => store('prefs-unsaved') === '[]'", timeout=5000)


def test_a_change_never_saved_moves_across_at_the_next_start(browser, player):
    """Shuffle, then quit while the player can't save it (on a Mac,
    quitting stops the player as the window closes): next start, this
    browser's newer value goes to the settings file, though it has one."""
    app, url, _ = player
    app.set_prefs({"shuffle": False, "repeat": "off"})
    ctx, pg, errors = _open(browser, url)
    try:
        restore = _failing_saves(app)
        pg.locator("#btn-shuffle").click()
        sync_api.expect(pg.locator(".toast.error").last).to_be_visible()
        pg.close(run_before_unload=False)
        restore()
        assert app.prefs()["shuffle"] is False
        again = ctx.new_page()
        again.on("pageerror", lambda e: errors.append(str(e)))
        again.goto(url)
        again.wait_for_function("() => S.lib && launch.ready")
        assert again.evaluate("S.shuffle") is True
        assert app.prefs() == {"shuffle": True, "repeat": "off"}
    finally:
        ctx.close()
    assert not errors, errors


def test_a_failed_move_at_start_keeps_this_browsers_newer_value(browser, player):
    """At start, this browser's unsaved shuffle should go to the settings
    file, but the file can't be written: the window goes by its own copy
    (not the file's older one), keeps it in this browser, and saves it
    once the player can."""
    app, url, _ = player
    app.set_prefs({"shuffle": False})
    restore = _failing_saves(app)
    ctx, pg, errors = _open(browser, url, {"shuffle": "1", "prefs-unsaved": '["shuffle"]'})
    try:
        assert pg.evaluate("S.shuffle") is True
        assert pg.evaluate("localStorage.getItem('sp.shuffle')") == "1"
        assert app.prefs()["shuffle"] is False
        restore()
        pg.evaluate("window.dispatchEvent(new Event('focus'))")
        deadline = time.time() + 5
        while app.prefs()["shuffle"] is not True and time.time() < deadline:
            time.sleep(0.05)
        assert app.prefs()["shuffle"] is True
        # Unmarked when the save's answer arrives (see above).
        pg.wait_for_function("() => store('prefs-unsaved') === '[]'", timeout=5000)
    finally:
        ctx.close()
    assert not errors, errors


def test_catching_up_shows_a_new_start_page(page, player):
    app = player[0]
    open_settings(page, "general")
    assert page.locator("#start-page").input_value() == "radio"
    app.set_prefs({"start_page": "home"})
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => document.querySelector('#start-page').value === 'home'")


# ---- Settings › General › Appearance ------------------------------------------

def test_appearance_is_dark_by_default_and_can_match_the_computer(page):
    theme = "() => document.documentElement.dataset.theme === '%s'"
    bg = "getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()"
    page.emulate_media(color_scheme="light")
    page.wait_for_timeout(200)  # (the computer's change would come as an event)
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"  # nothing chosen: dark
    assert page.evaluate(bg) == "#0e1013"
    open_settings(page, "general")
    page.get_by_label("Appearance").select_option("system")
    page.wait_for_function(theme % "light")  # now it follows the computer
    assert page.evaluate(bg) == "#f6f5f2"
    page.emulate_media(color_scheme="dark")
    page.wait_for_function(theme % "dark")


def test_choosing_light_or_dark_overrides_the_computer_and_is_kept(page, player, browser):
    app, url, _ = player
    page.emulate_media(color_scheme="dark")
    open_settings(page, "general")
    page.get_by_label("Appearance").select_option("light")
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()") == "#f6f5f2"
    deadline = time.time() + 5
    while app.prefs().get("appearance") != "light" and time.time() < deadline:
        time.sleep(0.05)
    assert app.prefs()["appearance"] == "light"
    # A window of its own with nothing stored, on a dark computer: light.
    ctx = browser.new_context(color_scheme="dark")
    try:
        other = ctx.new_page()
        other.goto(url)
        other.wait_for_function("() => typeof S !== 'undefined' && S.lib && launch.ready")
        assert other.evaluate("document.documentElement.dataset.theme") == "light"
        assert other.evaluate("stationTheme.get()") == "light"
    finally:
        ctx.close()


def test_a_window_opens_in_its_appearance_before_drawing(browser, player):
    """This browser's copy colours the page before anything's drawn, so it
    doesn't flash the wrong colours while the settings load."""
    _app, url, _ = player
    ctx = browser.new_context(color_scheme="dark")
    try:
        pg = ctx.new_page()
        # Noted as the page's body arrives, before the settings come in.
        pg.add_init_script("""localStorage.setItem('sp.appearance', 'light');
          document.addEventListener('DOMContentLoaded', () => {
            window.themeAtStart = document.documentElement.dataset.theme;
          });""")
        pg.goto(url)
        assert pg.evaluate("window.themeAtStart") == "light"
        assert pg.locator('meta[name="theme-color"]').get_attribute("content") == "#f6f5f2"
    finally:
        ctx.close()


def test_appearance_changed_in_another_window_is_picked_up(page, player):
    app = player[0]
    page.emulate_media(color_scheme="dark")
    app.set_prefs({"appearance": "light"})
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("() => document.documentElement.dataset.theme === 'light'")



def test_the_mac_apps_window_is_told_the_appearance(browser, player):
    """In the Mac app, theme.js tells the window, so its title bar
    matches (station_appkit/macwindow.py)."""
    app, url, _ = player
    ctx = browser.new_context()
    try:
        pg = ctx.new_page()
        pg.add_init_script("""window.told = [];
          window.webkit = { messageHandlers: { stationApp: { postMessage: (m) => window.told.push(m) } } };""")
        pg.goto(url)
        pg.wait_for_function("() => typeof S !== 'undefined' && S.lib && launch.ready")
        assert pg.evaluate("told.filter((m) => m.startsWith('appearance:'))")[0] == "appearance:dark"  # the default
        open_settings(pg, "general")
        pg.get_by_label("Appearance").select_option("system")
        assert pg.evaluate("told.filter((m) => m.startsWith('appearance:')).at(-1)") == "appearance:system"
    finally:
        ctx.close()


def test_run_from_its_disk_image_the_mac_app_moves_before_it_updates(browser, player):
    """Opened from the disk image, Update now can't work: the notice and
    Settings offer Move to Applications, which the app's window does
    (station_appkit/macmove.py); in a browser they say how instead."""
    app, url, _ = player
    app.desktop.bundled = True
    app.move_first = True
    app.latest_version = "99.0.0"
    ctx = browser.new_context()
    try:
        pg = ctx.new_page()
        pg.add_init_script("""window.told = [];
          window.webkit = { messageHandlers: { stationApp: { postMessage: (m) => window.told.push(m) } } };""")
        pg.goto(url)
        note = pg.locator("#update")
        note.wait_for(state="visible")
        sync_api.expect(note).to_contain_text("Move it into Applications first")
        sync_api.expect(note.get_by_role("button", name="Update now")).to_have_count(0)
        note.get_by_role("button", name="Move to Applications").click()
        assert pg.evaluate("told.filter((m) => m === 'move').length") == 1
        open_settings(pg, "general")
        sync_api.expect(pg.locator("#move-first")).to_contain_text(
            "Station Player is open from its disk image or Downloads, where Update now and start at login can't work.")
        sync_api.expect(pg.locator("#btn-update")).to_have_count(0)
        sync_api.expect(pg.locator('#view input[data-key="login"]')).to_be_disabled()
        pg.locator("#btn-move").click()
        assert pg.evaluate("told.filter((m) => m === 'move').length") == 2
        # Without the app's window (a browser tab): how to move it, and no button.
        tab = ctx.new_page()
        tab.goto(url)
        tab.locator("#update").wait_for(state="visible")
        sync_api.expect(tab.locator("#update")).to_contain_text("drag it into your Applications folder")
        sync_api.expect(tab.locator("#update").get_by_role("button", name="Move to Applications")).to_have_count(0)
        sync_api.expect(tab.locator("#update").get_by_role("button", name="Update now")).to_have_count(0)
    finally:
        ctx.close()


def test_backup_and_restore_in_settings(page, player, tmp_path):
    """Settings › Backup: a backup downloaded, the settings changed, the
    backup chosen (said what's in it), restored; the page loads again and
    says so, with what was there before kept."""
    app = player[0]
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_settings(page, "backup")
    link = page.locator("#backup-download")
    assert link.get_attribute("href") == "/api/backup"
    page.locator("#backup-passwords").check()
    assert link.get_attribute("href") == "/api/backup?passwords=1"
    assert "keep it somewhere safe" in page.locator("#backup-passwords-warning").inner_text()
    page.locator("#backup-passwords").uncheck()
    with page.expect_download() as got:
        link.click()
    saved = tmp_path / "backup.zip"
    got.value.save_as(saved)
    assert got.value.suggested_filename.startswith("Station Player backup ")
    assert got.value.suggested_filename.endswith(".zip") and got.value.suggested_filename.count(".zip") == 1
    stations = [s["url"] for s in app.store.config.stations]
    with app._change(rescan=False) as cfg:
        cfg.stations = [{"name": "Changed", "url": "https://example.com/changed"}]
    page.locator("#backup-file").set_input_files(str(saved))
    page.wait_for_selector("#backup-waiting")
    text = page.locator("#backup-waiting").inner_text()
    assert "backup.zip was made" in text and f"It has {len(stations)} radio station" in text
    assert "Restoring replaces Station Player's settings" in text
    assert [s["url"] for s in app.store.config.stations] == ["https://example.com/changed"]  # not yet
    page.locator("#backup-restore").click()
    page.wait_for_selector("#backup-done")
    assert "Restored from backup.zip" in page.locator("#backup-done").inner_text()
    assert "before-restore-" in page.locator("#backup-saved").inner_text()
    assert [s["url"] for s in app.store.config.stations] == stations
    # Choosing another: how the last restore went is over.
    page.locator("#backup-file").set_input_files({"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hello"})
    page.wait_for_selector("#backup-error")
    assert "That isn't a Station Player backup" in page.locator("#backup-error").inner_text()
    assert page.locator("#backup-done").count() == 0
    page.reload()  # and it's said once
    open_settings(page, "backup")
    assert page.locator("#backup-done").count() == 0
    assert not errors


# ---------- every page, checked by axe-core ----------


def test_every_page_passes_the_accessibility_checks_in_light_and_dark(page, player):
    """axe-core against WCAG 2.1 AA (contrast, names, labels, roles…) on
    every page, in both themes: Home, Radio, Discover, Up next, the clock,
    Recordings, Help, a folder of music and a track playing, every Settings
    tab, and ambient mode."""
    problems = {}

    def check(where):
        if found := accessibility_problems(page):
            problems[where] = found

    for theme in ("light", "dark"):
        open_settings(page, "general")
        page.locator("#appearance").select_option(theme)
        page.wait_for_function(f"() => document.documentElement.dataset.theme === '{theme}'")
        for view in ("home", "radio", "discover", "upnext", "clock", "recordings", "help"):
            page.locator(f".nav-item[data-view={view}]").click()
            page.wait_for_function(f"() => S.view.type === '{view}'")
            check(f"{theme}: {view}")
        page.locator("#nav-folders .nav-item").first.click()
        page.wait_for_selector("#view tbody tr")
        check(f"{theme}: a folder")
        page.locator("#view tbody tr").first.dblclick()
        page.wait_for_function("() => !audio.paused")
        check(f"{theme}: playing")
        for tab in ("general", "music", "playback", "radio", "alarm", "remote", "car", "log", "backup"):
            open_settings(page, tab)
            check(f"{theme}: Settings › {tab}")
        page.evaluate("openAmbient()")
        page.wait_for_function("() => !document.querySelector('#ambient').hidden")
        check(f"{theme}: ambient")
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.querySelector('#ambient').hidden")
    assert problems == {}


def test_the_phone_remote_passes_the_accessibility_checks(browser, player):
    """The page a phone opens (Settings › Phone remote), in the phone's
    light and dark."""
    from station_player.remote import RemoteServer
    app = player[0]
    app.store.config.remote = True
    app.store.config.remote_token = app.store.config.remote_token or "test-token"
    remote = RemoteServer(app, 0, host="127.0.0.1")
    try:
        for scheme in ("light", "dark"):
            ctx = browser.new_context(color_scheme=scheme)
            phone = ctx.new_page()
            errors = []
            phone.on("pageerror", lambda e: errors.append(str(e)))
            phone.goto(f"http://127.0.0.1:{remote.port}/r/{app.store.config.remote_token}/")
            phone.get_by_text("Test FM").wait_for()  # its station list, drawn
            assert accessibility_problems(phone) == [], scheme
            assert not errors, errors
            ctx.close()
    finally:
        remote.stop()
