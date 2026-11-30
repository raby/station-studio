"""The page's el(): what it's given goes in as elements, however deeply the
lists of them nest. Settings › App's "Its own icon in the Dock or
taskbar" is a list inside the tab's list, and el() flattened one level
only, so a browser tab showed "[object HTMLHeadingElement],…" there."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
PAGES = {
    "server": ROOT / "server" / "station_server" / "static" / "app.js",
    "player": ROOT / "player" / "station_player" / "static" / "js" / "core.js",
}
# Just enough of a document for el(): elements that remember their children.
FAKE_DOM = """
class Node { constructor(name) { this.name = name; this.kids = []; } append(c) { this.kids.push(c); } setAttribute() {} addEventListener() {} }
const document = {
  createElement: (tag) => new Node(tag),
  createTextNode: (text) => { const n = new Node("#text"); n.text = text; return n; },
};
"""


def _el_source(page: Path) -> str:
    src = page.read_text(encoding="utf-8")
    match = re.search(r"^function el\(.*?^}\n", src, re.S | re.M)
    assert match, page
    return match.group(0)


@pytest.mark.parametrize("app", sorted(PAGES))
def test_el_puts_in_elements_from_lists_inside_lists(app):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    script = FAKE_DOM + _el_source(PAGES[app]) + """
const tab = [el("p"), [el("h3"), el("p"), [el("button")]], null, "words", el("p")];
const root = el("div", {}, tab);
console.log(JSON.stringify(root.kids.map((k) => k.name === "#text" ? k.text : k.name)));
"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["p", "h3", "p", "button", "words", "p"]
