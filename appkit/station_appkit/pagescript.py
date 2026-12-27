"""A page's script, kept as one file per part and served joined as one
(Station Player's and Station Server's /app.js).

The parts are in a folder of the app's (static/js/) and run in the order
given: they share their names (one part's function is another's to call,
and the page's tests use them too), every function is there before any of
it runs, and nothing can run between one part and the next. Joined, it's
the same script the page would have as one file; nothing builds it.

A part named "appkit/<name>" is one of station_appkit's own (page/,
here), the same in every app's page: the shared helpers and new-version
UI. The others are the app's, in its folder.

The map (/app.js.map) maps each line of it back to its file, for the
browser's developer tools: their Sources panel, breakpoints, and the file
and line they show for an error. It carries the parts' text too, so they
needn't be served on their own (appkit's aren't, in any app's folder).
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"

# station_appkit's own parts, for every app's page.
KIT_DIR = Path(__file__).parent / "page"
KIT = "appkit/"

JS_TYPE = "text/javascript; charset=utf-8"
MAP_TYPE = "application/json"


def _vlq(value: int) -> str:
    n = (-value << 1) | 1 if value < 0 else value << 1
    out = ""
    while True:
        digit, n = n & 31, n >> 5
        out += _B64[digit | (32 if n else 0)]
        if not n:
            return out


class PageScript:
    """`parts` (names of .js files in `js_dir`, in the order they run),
    served at `url`, with its source map at `url` + ".map"."""

    def __init__(self, js_dir: Path, parts: Sequence[str], url: str = "/app.js") -> None:
        self.js_dir = Path(js_dir)
        self.parts = tuple(parts)
        self.url = url
        self.map_url = url + ".map"

    def where(self, part: str) -> tuple[Path, str]:
        """A part's file, and the path the map names it by."""
        if part.startswith(KIT):
            name = part[len(KIT):]
            return KIT_DIR / f"{name}.js", f"{KIT}{name}.js"
        return self.js_dir / f"{part}.js", f"{self.js_dir.name}/{part}.js"

    def texts(self) -> list[tuple[str, str]]:
        """(the path the map names it by, its text ending in a newline) for
        each part, in order."""
        out = []
        for part in self.parts:
            path, named = self.where(part)
            text = path.read_text(encoding="utf-8")
            out.append((named, text if text.endswith("\n") else text + "\n"))
        return out

    def script(self) -> bytes:
        """The parts joined, and where its source map is."""
        joined = "".join(text for _, text in self.texts())
        return (joined + f"//# sourceMappingURL={self.map_url}\n").encode("utf-8")

    def source_map(self) -> bytes:
        """A source map (version 3) for script(): each of its lines is the
        same line of one of the parts, whose text it holds."""
        sources, contents, segments = [], [], []
        last_source, last_line = 0, 0
        for index, (path, text) in enumerate(self.texts()):
            sources.append(path)
            contents.append(text)
            for line in range(text.count("\n")):
                segments.append("A" + _vlq(index - last_source) + _vlq(line - last_line) + "A")
                last_source, last_line = index, line
        name = self.url.rsplit("/", 1)[-1]
        return json.dumps({"version": 3, "file": name, "sources": sources,
                           "sourcesContent": contents, "names": [],
                           "mappings": ";".join(segments)}).encode("utf-8")

    def serve(self, path: str) -> tuple[bytes, str] | None:
        """(body, content type) when `path` is the script or its map, else
        None. Raises OSError or UnicodeDecodeError when a part can't be read
        (a broken install): say so rather than serve half a page."""
        if path == self.url:
            return self.script(), JS_TYPE
        if path == self.map_url:
            return self.source_map(), MAP_TYPE
        return None
