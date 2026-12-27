"""The page's script: static/js/'s parts, joined as /app.js, with a source
map back to them (station_appkit.pagescript, tested there), and how the
page is served it."""
import json
import re

from station_server import pagescript
from test_app import api  # noqa: F401 (fixture)

PAGE = pagescript.PAGE


def test_every_part_is_in_the_page_and_nothing_else_is():
    on_disk = {p.stem for p in pagescript.JS_DIR.glob("*.js")}
    assert on_disk == set(pagescript.PARTS)
    assert len(pagescript.PARTS) == len(set(pagescript.PARTS))
    assert not (pagescript.JS_DIR.parent / "app.js").exists()  # served joined, not as a file


def test_parts_join_into_one_strict_script():
    texts = [(pagescript.JS_DIR / f"{name}.js").read_text(encoding="utf-8") for name in pagescript.PARTS]
    assert all(t.endswith("\n") for t in texts)
    assert texts[0].startswith('"use strict";\n')
    # Only the first line of the whole script can make it strict.
    assert not any(re.match(r'\s*(//[^\n]*\n\s*)*["\']use strict', t) for t in texts[1:])
    # Each part starts at one of the script's section headings.
    assert all(t.startswith("// ---------- ") for t in texts[1:])
    assert PAGE.script().decode("utf-8") == "".join(texts) + "//# sourceMappingURL=/app.js.map\n"


def test_the_page_is_served_its_script_and_map_and_the_parts_they_name(api):  # noqa: F811
    status, body = api("/app.js")
    assert status == 200 and body == PAGE.script()
    status, body = api("/app.js.map")
    assert status == 200 and body == json.loads(PAGE.source_map())  # (api reads JSON for us)
    assert body["sources"] == [f"js/{name}.js" for name in pagescript.PARTS]
    status, body = api("/js/boot.js")  # where the map sends the browser's developer tools
    assert status == 200 and body == (pagescript.JS_DIR / "boot.js").read_bytes()
    status, body = api("/")
    assert b'<script src="/app.js"></script>' in body


def test_a_part_missing_is_an_error_not_half_a_page(api, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PAGE, "js_dir", tmp_path / "nothing")
    status, body = api("/app.js")
    assert status == 500 and "Part of the page is missing" in body["error"]
