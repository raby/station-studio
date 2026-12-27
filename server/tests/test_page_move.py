"""The new-version note on the page (station_appkit's page/updates.js,
with Station Server's KIT from static/js/updates.js), run in Node: opened
from its disk image, the Mac app can't update itself, so the note offers
Move to Applications (the app's window moves it; see
station_appkit/macmove.py) in place of Update now, and in a browser tab
it says how to move it instead."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from station_appkit.pagescript import KIT_DIR
from station_server import pagescript


def kit() -> str:
    """Station Server's KIT: what the shared new-version code needs of it."""
    src = (pagescript.JS_DIR / "updates.js").read_text(encoding="utf-8")
    found = re.search(r"^const KIT = \{.*?^\};\n", src, re.S | re.M)
    assert found
    return found.group(0)


HARNESS = """
class Node {
  constructor(name) { this.name = name; this.kids = []; this.attrs = {}; this.on = {}; }
  append(c) { this.kids.push(c); }
  replaceChildren(...kids) { this.kids = kids; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, f) { this.on[type] = f; }
  get text() { return this.name === "#text" ? this.value : this.kids.map((k) => k.text).join(""); }
}
const document = {
  createElement: (tag) => new Node(tag),
  createTextNode: (text) => { const n = new Node("#text"); n.value = text; return n; },
};
const box = new Node("div");
const $ = () => box;
const remember = () => null;
const remoteView = () => false;
const told = [];
const tellApp = (m) => { told.push(m); return true; };
const S = { state: { update: "9.9.0", update_notes: [], can_update: true, move_first: true, release_page: "https://x/r" } };
const buttons = (n) => n.name === "button" ? [n] : n.kids.flatMap(buttons);
"""


def _run(native: bool, steps: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    shared = [(KIT_DIR / f"{name}.js").read_text(encoding="utf-8") for name in ("helpers", "updates")]
    script = HARNESS + f"const NATIVE = {str(native).lower()};\n" + "".join(shared) + kit() + steps
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, encoding="utf-8", check=True).stdout)


def test_in_the_apps_window_the_note_moves_it_first():
    out = _run(True, """
      renderUpdate();
      const names = buttons(box).map((b) => b.text);
      buttons(box).find((b) => b.text === "Move to Applications").on.click();
      console.log(JSON.stringify({ names, told, text: box.text }));
    """)
    assert out["names"] == ["Move to Applications", "Not now"]
    assert out["told"] == ["move"]
    assert "Move it into Applications first: it can't update from its disk image or Downloads." in out["text"]


def test_in_a_browser_tab_the_note_says_how_to_move_it():
    out = _run(False, """
      renderUpdate();
      console.log(JSON.stringify({ names: buttons(box).map((b) => b.text), text: box.text }));
    """)
    assert out["names"] == ["Not now"]
    assert "To update, quit Station Server, drag it into your Applications folder and open it from there." in out["text"]


def test_in_applications_the_note_updates_as_before():
    out = _run(True, """
      S.state.move_first = false;
      renderUpdate();
      console.log(JSON.stringify({ names: buttons(box).map((b) => b.text), text: box.text }));
    """)
    assert out["names"] == ["Update now", "Not now"]
    assert "Applications" not in out["text"]


def test_settings_say_why_in_the_window_and_how_in_a_tab():
    inside = _run(True, "console.log(JSON.stringify(movedFirstSettingsText()));")
    assert inside == ("Station Server is open from its disk image or Downloads, where Update now and start at login "
                      "can't work.")
    tab = _run(False, "console.log(JSON.stringify(movedFirstSettingsText()));")
    assert tab.endswith(" Quit Station Server, drag it into your Applications folder and open it from there.")
