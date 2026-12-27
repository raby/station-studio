"""The page's el(): what it's given goes in as elements, however deeply the
lists of them nest. Settings › General's "Its own icon in the Dock or
taskbar" is a list inside the tab's list, and el() flattened one level
only, so a browser tab showed "[object HTMLHeadingElement],…" there."""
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


# Just enough of a document for el(): elements that remember their children.
FAKE_DOM = """
class Node { constructor(name) { this.name = name; this.kids = []; } append(c) { this.kids.push(c); } setAttribute() {} addEventListener() {} }
const document = {
  createElement: (tag) => new Node(tag),
  createTextNode: (text) => { const n = new Node("#text"); n.text = text; return n; },
};
"""


def _el_source(src: str) -> str:
    match = re.search(r"^function el\(.*?^}\n", src, re.S | re.M)
    assert match, "no el() in the page script"
    return match.group(0)


def test_el_puts_in_elements_from_lists_inside_lists():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    script = FAKE_DOM + _el_source(page_script()) + """
const tab = [el("p"), [el("h3"), el("p"), [el("button")]], null, "words", el("p")];
const root = el("div", {}, tab);
console.log(JSON.stringify(root.kids.map((k) => k.name === "#text" ? k.text : k.name)));
"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["p", "h3", "p", "button", "words", "p"]
