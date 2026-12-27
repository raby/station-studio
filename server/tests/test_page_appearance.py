"""Settings › General › Appearance on the page (static/js/, setState), run in
Node: it follows what the app says, also from another window, but not on
a phone (Phone access follows the phone), and not from a poll that was
asked for before this window's own change (that would put the old
setting back for a moment)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from station_server import pagescript


def page_script() -> str:
    """The page's script as the browser gets it: static/js/'s parts joined."""
    return pagescript.PAGE.script().decode("utf-8")


HARNESS = """
const S = {};
const shown = [];
const stationTheme = { now: "system", get() { return this.now; }, set(v) { this.now = v; shown.push(v); } };
let clock = 0;
const performance = { now: () => clock };
"""


def _run(steps: str) -> list:
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    src = page_script()
    changed = re.search(r"^let appearanceChangedAt = .*;\n", src, re.M)
    set_state = re.search(r"^function setState\(.*?^}\n", src, re.S | re.M)
    assert changed and set_state
    script = HARNESS + changed.group(0) + set_state.group(0) + steps + "\nconsole.log(JSON.stringify(shown));"
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def test_the_page_follows_what_the_app_says():
    assert _run('setState({ appearance: "dark" }); setState({ appearance: "dark" });'
                ' setState({ appearance: "light" });') == ["dark", "light"]


def test_a_phone_follows_the_phone():
    assert _run('setState({ appearance: "dark", remote_view: true });') == []


def test_an_old_poll_doesnt_undo_a_change_here():
    shown = _run("""
      clock = 10; const asked = performance.now();       // a poll sets off
      clock = 20; appearanceChangedAt = performance.now(); stationTheme.set("light");  // chosen here
      clock = 30; setState({ appearance: "system" }, { askedAt: asked });  // the old poll comes back
      clock = 40; setState({ appearance: "light" }, { askedAt: 35 });     // a later one agrees
      clock = 50; setState({ appearance: "dark" }, { askedAt: 45 });      // another window's change
    """)
    assert shown == ["light", "dark"]
