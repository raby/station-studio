"""The page's script: static/js/'s parts, joined as /app.js, with a source
map back to them (station_appkit.pagescript, tested there; how it's
served: test_server.py)."""
import json
import re

from station_player import pagescript

PAGE = pagescript.PAGE


def test_every_part_is_in_the_page_and_nothing_else_is():
    on_disk = {p.stem for p in pagescript.JS_DIR.glob("*.js")}
    own = [name for name in pagescript.PARTS if not name.startswith("appkit/")]
    assert on_disk == set(own)
    # station_appkit's, the same in every app's page, right after the core.
    assert pagescript.PARTS[1:3] == ("appkit/helpers", "appkit/updates")
    assert len(pagescript.PARTS) == len(set(pagescript.PARTS))
    assert PAGE.js_dir == pagescript.JS_DIR and PAGE.parts == pagescript.PARTS


def test_parts_join_into_one_strict_script():
    texts = [PAGE.where(name)[0].read_text(encoding="utf-8") for name in pagescript.PARTS]
    assert all(t.endswith("\n") for t in texts)
    assert texts[0].startswith('"use strict";\n')
    # Only the first line of the whole script can make it strict.
    assert not any(re.match(r'\s*(//[^\n]*\n\s*)*["\']use strict', t) for t in texts[1:])
    # Each part starts at one of the script's section headings.
    assert all(t.startswith("// ---------- ") for t in texts[1:])
    assert PAGE.script().decode("utf-8") == "".join(texts) + "//# sourceMappingURL=/app.js.map\n"


def test_source_map_names_the_parts_where_the_page_serves_them():
    source_map = json.loads(PAGE.source_map())
    # Its own at /js/<part>.js; appkit's aren't served alone, so the map holds them all.
    assert source_map["sources"] == [name + ".js" if name.startswith("appkit/") else f"js/{name}.js"
                                     for name in pagescript.PARTS]
    assert source_map["sourcesContent"] == [text for _, text in PAGE.texts()]
