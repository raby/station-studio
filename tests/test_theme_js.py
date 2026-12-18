"""Settings › General › Appearance in all three apps: the same theme.js colours each
page before it's drawn, and each stylesheet's light colours hang off the
data-theme it sets (not the computer's setting alone)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPIES = {
    "studio": ROOT / "web" / "static" / "theme.js",
    "player": ROOT / "player" / "station_player" / "static" / "theme.js",
    "server": ROOT / "server" / "station_server" / "static" / "theme.js",
}
PAGES = {
    "studio": (ROOT / "web" / "src" / "app.html", "station-studio:appearance"),
    "player": (ROOT / "player" / "station_player" / "static" / "index.html", "sp.appearance"),
    "server": (ROOT / "server" / "station_server" / "static" / "index.html", "station-server:appearance"),
}
STYLES = {
    "studio": ROOT / "web" / "src" / "lib" / "theme.css",
    "player": ROOT / "player" / "station_player" / "static" / "style.css",
    "server": ROOT / "server" / "station_server" / "static" / "style.css",
}


def test_the_three_copies_of_theme_js_are_the_same():
    texts = {app: path.read_text(encoding="utf-8") for app, path in COPIES.items()}
    assert texts["player"] == texts["studio"] == texts["server"]


def test_each_page_loads_theme_js_in_its_head_before_drawing():
    for app, (page, key) in PAGES.items():
        html = page.read_text(encoding="utf-8")
        head = html[: html.index("</head>")]
        tag = re.search(r'<script src="/theme.js" data-key="([^"]+)"></script>', head)
        assert tag, app
        assert tag.group(1) == key, app
        # A plain script (not async or defer), so it runs before the body is drawn.
        assert "defer" not in tag.group(0) and "async" not in tag.group(0)
        # One window-bar colour, set by theme.js, not two by media query.
        metas = re.findall(r'<meta name="theme-color"[^>]*>', head)
        assert len(metas) == 1 and 'data-light="' in metas[0] and 'data-dark="' in metas[0], app


def test_light_colours_follow_the_setting_not_only_the_computer():
    for app, css in STYLES.items():
        text = css.read_text(encoding="utf-8")
        assert "prefers-color-scheme" not in text, app
        assert ':root[data-theme="light"] {' in text, app
