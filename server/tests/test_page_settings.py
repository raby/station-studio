"""Settings' tabs on the page (static/js/, renderSettings), run in Node:
General first (with what were Start-up and Updates) and Backup last, as in
Station Player and Station Studio; a link to a tab General took in (the Mac
app's Check for Updates… asks for "updates") opens General, at Updates."""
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
class Node {
  constructor(name) { this.name = name; this.kids = []; this.attrs = {}; this.on = {}; }
  append(c) { this.kids.push(c); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, f) { this.on[type] = f; }
  get text() { return this.name === "#text" ? this.value : this.kids.map((k) => k.text).join(" "); }
}
const document = {
  createElement: (tag) => new Node(tag),
  createTextNode: (text) => { const n = new Node("#text"); n.value = text; return n; },
};
const all = (n) => [n, ...n.kids.flatMap(all)];
const scrolled = [];
const $ = (sel) => ({ scrollIntoView: () => scrolled.push(sel) });
const requestAnimationFrame = (f) => f();
const NATIVE = true;
const S = { state: { version: "1.0.0", login: false, open_window: true, mac_app: true }, view: { type: "settings" } };
// What the other tabs and General's parts draw is their own tests' business.
const stub = (id) => () => el("div", { id });
const appearanceSetting = stub("appearance"), updateSettings = stub("update-settings");
const studioSettings = stub("studio"), internetSettings = stub("internet"), websiteSettings = stub("website");
const phoneSettings = stub("phone"), alertsSettings = stub("alerts"), backupSettings = stub("backup");
const btn = (label) => el("button", {}, label);
const tabBar = (label, tabs, current) => el("div", { role: "tablist" },
  tabs.map(([id, words]) => el("button", { id: `tab-${id}`, "aria-selected": String(id === current) }, words)));
const tabPage = (current, ...kids) => el("div", { role: "tabpanel", "aria-labelledby": `tab-${current}` }, ...kids);
const show = (tab) => {
  S.view.tab = tab;
  const page = renderSettings();
  const nodes = all(page);
  return {
    tabs: nodes.filter((n) => n.attrs.id?.startsWith("tab-")).map((n) => n.text),
    selected: nodes.find((n) => n.attrs["aria-selected"] === "true").text,
    ids: nodes.map((n) => n.attrs.id).filter(Boolean),
    text: page.text,
    tabAfter: S.view.tab,
    scrolled: scrolled.splice(0),
  };
};
"""


def _run(steps: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    src = page_script()
    parts = []
    for name in ("el", "renderSettings"):
        found = re.search(rf"^function {name}\(.*?^}}\n", src, re.S | re.M)
        assert found, name
        parts.append(found.group(0))
    for name in ("SETTINGS_TABS", "OLD_SETTINGS_TABS"):
        found = re.search(rf"^const {name} = .*?;\n", src, re.S | re.M)
        assert found, name
        parts.append(found.group(0))
    script = HARNESS + "".join(parts) + steps
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def test_general_comes_first_with_start_up_and_updates_and_backup_last():
    got = _run("console.log(JSON.stringify(show(undefined)));")
    assert got["tabs"] == ["General", "Station Studio", "Internet", "Website", "Phone access", "Alerts", "Backup"]
    assert got["selected"] == "General"
    # Start at login and Updates are on it now, with Appearance and the window.
    assert {"appearance", "updates-heading", "update-settings"} <= set(got["ids"])
    assert "Start Station Server when I log in" in got["text"]
    assert "Open in Station Server's own window" in got["text"]
    assert got["scrolled"] == []


@pytest.mark.parametrize("old", ["app", "startup", "updates"])
def test_a_link_to_a_tab_general_took_in_opens_general(old):
    got = _run(f"console.log(JSON.stringify(show({json.dumps(old)})));")
    assert got["selected"] == "General" and got["tabAfter"] == "general"
    # Check for Updates… (the Mac app asks for "updates") goes to them.
    assert got["scrolled"] == (["#updates-heading"] if old == "updates" else [])


def test_the_move_first_note_is_said_once_with_a_pointer_by_start_at_login():
    got = _run("""
      S.state.move_first = true;
      console.log(JSON.stringify(show("general")));""")
    assert "This works once Station Server is in your Applications folder: see Updates, below." in got["text"]
    assert "where Update now and start at login can't work" not in got["text"]  # that's Updates' own note
