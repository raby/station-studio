"""A page's script kept as parts and served joined, with a source map back
to them (station_appkit.pagescript: Station Player's and Station Server's
/app.js). Each app's own parts: its test_pagescript.py."""
import json

import pytest

from station_appkit import pagescript
from station_appkit.pagescript import PageScript

_B64 = {c: i for i, c in enumerate(pagescript._B64)}


def decode_vlq(text):
    values, value, shift = [], 0, 0
    for c in text:
        digit = _B64[c]
        value += (digit & 31) << shift
        if digit & 32:
            shift += 5
            continue
        values.append(-(value >> 1) if value & 1 else value >> 1)
        value, shift = 0, 0
    return values


def mapped_lines(source_map):
    """[(source path, its line)] for each line of the script, from the map."""
    out, source, line = [], 0, 0
    for segment in source_map["mappings"].split(";"):
        col, d_source, d_line, d_col = decode_vlq(segment)
        assert (col, d_col) == (0, 0)
        source, line = source + d_source, line + d_line
        out.append((source_map["sources"][source], line))
    return out


@pytest.fixture
def page(tmp_path):
    js = tmp_path / "js"
    js.mkdir()
    (js / "core.js").write_text('"use strict";\nconst S = {};\nfunction go() {}\n', encoding="utf-8")
    (js / "views.js").write_text("// ---------- views\nfunction render() {\n  go();\n}\n", encoding="utf-8")
    (js / "boot.js").write_text("// ---------- start-up\nrender();", encoding="utf-8")  # no last newline
    return PageScript(js, ("core", "views", "boot"))


def test_the_parts_are_joined_in_their_order_with_where_the_map_is(page):
    assert page.script().decode() == (
        '"use strict";\nconst S = {};\nfunction go() {}\n'
        "// ---------- views\nfunction render() {\n  go();\n}\n"
        "// ---------- start-up\nrender();\n"
        "//# sourceMappingURL=/app.js.map\n")


def test_the_map_points_each_line_at_its_part(page):
    script = page.script().decode().split("\n")[:-2]  # less the sourceMappingURL line and the end
    source_map = json.loads(page.source_map())
    assert source_map["version"] == 3 and source_map["file"] == "app.js" and source_map["names"] == []
    assert source_map["sources"] == ["js/core.js", "js/views.js", "js/boot.js"]
    lines = mapped_lines(source_map)
    assert lines == [("js/core.js", 0), ("js/core.js", 1), ("js/core.js", 2),
                     ("js/views.js", 0), ("js/views.js", 1), ("js/views.js", 2), ("js/views.js", 3),
                     ("js/boot.js", 0), ("js/boot.js", 1)]
    parts = {path: (page.js_dir / path[3:]).read_text(encoding="utf-8").split("\n") for path in source_map["sources"]}
    for generated, (path, line) in zip(script, lines):
        assert parts[path][line] == generated


def test_vlq_round_trips_wide_jumps():
    for value in (0, 1, -1, 15, 16, -16, 31, 32, 1000, -1000, 123456):
        assert decode_vlq(pagescript._vlq(value)) == [value]


def test_it_serves_the_script_and_the_map_and_nothing_else(page):
    assert page.serve("/app.js") == (page.script(), "text/javascript; charset=utf-8")
    assert page.serve("/app.js.map") == (page.source_map(), "application/json")
    assert page.serve("/style.css") is None and page.serve("/js/core.js") is None


def test_another_address_is_named_in_the_script_and_its_map(tmp_path):
    (tmp_path / "a.js").write_text("let a = 1;\n", encoding="utf-8")
    other = PageScript(tmp_path, ("a",), url="/remote/remote.js")
    assert other.script().endswith(b"//# sourceMappingURL=/remote/remote.js.map\n")
    assert json.loads(other.source_map())["file"] == "remote.js"
    assert other.serve("/remote/remote.js.map") is not None


def test_a_part_missing_is_an_error_not_half_a_page(page):
    (page.js_dir / "views.js").unlink()
    with pytest.raises(OSError):
        page.serve("/app.js")


def test_the_map_holds_each_parts_text_for_the_developer_tools(page):
    source_map = json.loads(page.source_map())
    assert source_map["sourcesContent"] == [text for _, text in page.texts()]
    assert source_map["sourcesContent"][2] == "// ---------- start-up\nrender();\n"


def test_appkit_parts_come_from_station_appkit_and_are_named_so(tmp_path):
    (tmp_path / "core.js").write_text("const S = {};\n", encoding="utf-8")
    page = PageScript(tmp_path, ("core", "appkit/helpers", "appkit/updates"))
    names = [name for name, _ in page.texts()]
    assert names == [f"{tmp_path.name}/core.js", "appkit/helpers.js", "appkit/updates.js"]
    assert page.texts()[1][1] == (pagescript.KIT_DIR / "helpers.js").read_text(encoding="utf-8")
    # Not served on their own: the map carries them.
    assert page.serve("/appkit/helpers.js") is None


def test_appkits_page_parts_are_its_shared_helpers_and_update_code():
    files = sorted(p.name for p in pagescript.KIT_DIR.glob("*.js"))
    assert files == ["helpers.js", "updates.js"]
    for name in files:
        first = (pagescript.KIT_DIR / name).read_text(encoding="utf-8").splitlines()[0]
        # Each says where it's from, in the joined page (and its heading).
        assert first.startswith("// ---------- shared: ") and f"station_appkit/page/{name}" in first
