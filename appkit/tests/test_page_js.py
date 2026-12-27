"""station_appkit's parts of Station Player's and Station Server's pages
(page/helpers.js, page/updates.js), run in Node with just enough of a
document: el(), and the new-version note, which each app fits to itself
with its KIT. (Each app's KIT: its page tests, and its browser tests.)"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from station_appkit.pagescript import KIT_DIR

# Just enough of a document: elements that remember their children.
FAKE_DOM = """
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
const $ = (sel) => (sel === "#update" ? box : null);  // the note; Settings isn't open
const NATIVE = false;
const tellApp = () => true;
const kept = {};
const buttons = (n) => n.name === "button" || n.name === "a" ? [n] : n.kids.flatMap(buttons);
"""


def run(steps: str, kit: str = "") -> object:
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    shared = "".join((KIT_DIR / f"{name}.js").read_text(encoding="utf-8") for name in ("helpers", "updates"))
    kit = kit or """
      let STATE = { version: "1.0.0", update: "1.1.0", update_notes: [], can_update: true };
      const KIT = {
        name: "Station Test", tag: "test-v",
        state: () => STATE, apply: (s) => { STATE = s; },
        remember: (k, v) => (v === undefined ? kept[k] || null : (kept[k] = v)),
        mayUpdate: () => true, updateHelp: () => "Help.",
      };
    """
    out = subprocess.run([node, "-e", FAKE_DOM + shared + kit + steps], capture_output=True, encoding="utf-8")  # (not Windows' code page)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_el_puts_in_elements_from_lists_inside_lists():
    # It flattened one level only: Settings › General's "Its own icon in the
    # Dock or taskbar" is a list inside the tab's list, and a browser tab
    # showed "[object HTMLHeadingElement],…" there.
    out = run("""
      const tab = [el("p"), [el("h3"), el("p"), [el("button")]], null, "words", el("p")];
      console.log(JSON.stringify(el("div", {}, tab).kids.map((k) => k.name === "#text" ? k.value : k.name)));
    """)
    assert out == ["p", "h3", "p", "button", "words", "p"]


def test_the_note_names_the_app_and_offers_update_now_or_not_now():
    out = run("""
      renderUpdate();
      const shown = { hidden: box.hidden, text: box.text, names: buttons(box).map((b) => b.text) };
      buttons(box).find((b) => b.text === "Not now").on.click();
      console.log(JSON.stringify({ shown, after: box.hidden, kept }));
    """)
    assert out["shown"] == {"hidden": False, "text": "Station Test 1.1.0 is out.Update nowNot now",
                            "names": ["Update now", "Not now"]}
    assert out["after"] is True and out["kept"] == {"dismissed-update": "1.1.0"}


def test_where_it_cant_update_itself_the_note_offers_the_download():
    out = run("""
      STATE.can_update = false; STATE.release_page = "https://example.com/r";
      renderUpdate();
      console.log(JSON.stringify(buttons(box).map((b) => [b.name, b.text, b.attrs.href || null])));
    """)
    assert out == [["a", "Download it", "https://example.com/r"], ["button", "Not now", None]]


def test_the_app_can_hide_the_note_or_give_another():
    out = run("""
      KIT.hidden = () => true;
      renderUpdate();
      const hidden = box.hidden;
      KIT.hidden = () => false;
      STATE.update = null;
      KIT.otherNote = () => [el("div", {}, "Something else.")];
      renderUpdate();
      const other = [box.hidden, box.text];
      KIT.otherNote = () => null;
      renderUpdate();
      console.log(JSON.stringify({ hidden, other, none: box.hidden }));
    """)
    assert out == {"hidden": True, "other": [False, "Something else."], "none": True}


def test_this_pages_own_update_is_shown_over_a_state_that_hasnt_caught_up():
    out = run("""
      U.updating = { version: "1.1.0", stage: "restarting" };
      STATE.updating = { version: "1.1.0", stage: "installing" };
      renderUpdate();
      const note = box.text;
      const settings = updateSettings().text;
      console.log(JSON.stringify({ note, settings }));
    """)
    assert out["note"] == "Restarting Station Test… 1.1.0 opens here by itself."
    assert out["settings"].startswith("Restarting Station Test… 1.1.0 opens here by itself.")


def test_settings_says_the_version_and_offers_the_update_and_the_apps_own_parts():
    out = run("""
      KIT.moreSettings = () => el("label", {}, "More.");
      console.log(JSON.stringify(updateSettings().text));
    """)
    assert out == "Station Test 1.1.0 is out. You have 1.0.0.Update to 1.1.0Check for updatesMore.Help."


def test_update_now_asks_the_app_first_and_stops_if_it_says_no():
    out = run("""
      const asked = [];
      KIT.mayUpdate = () => { asked.push("may"); return false; };
      globalThis.api = () => { asked.push("api"); };
      startUpdate("1.1.0").then(() => console.log(JSON.stringify(asked)));
    """)
    assert out == ["may"]


def test_a_failed_update_is_said_from_the_apps_state_once_its_over():
    out = run("""
      const failed = { version: "1.1.0", stage: "failed", error: "It broke.", page: "https://example.com/p" };
      globalThis.api = async () => ({ ...STATE, updating: { version: "1.1.0", stage: "downloading", percent: 5 } });
      globalThis.fetch = async () => ({ ok: true, json: async () => ({ ...STATE, updating: failed }) });
      startUpdate("1.1.0").then(() => {
        renderUpdate();
        console.log(JSON.stringify({ mine: U.updating, note: box.text, settings: updateSettings().text }));
      });
    """)
    assert out["mine"] is None
    assert "It broke. Download it yourself." in out["note"] and "Update now" in out["note"]
    assert out["settings"].startswith("Station Test 1.1.0 is out. You have 1.0.0.It broke. Download it yourself.")
