"""The page's script, /app.js: one file per part of the page (static/js/,
below), served joined in this order, with /app.js.map back to them
(station_appkit.pagescript, which Station Player's page uses too).
"""
from __future__ import annotations

from pathlib import Path

from station_appkit.pagescript import PageScript

JS_DIR = Path(__file__).parent / "static" / "js"

# In the order they run. Each part's top-level code runs as the page
# loads, so a part that uses another's names as it loads comes after it.
PARTS = (
    "core",       # the page's state and small helpers
    "appkit/helpers",  # station_appkit's, as in every Station app's page: el(), icon()
    "appkit/updates",  # station_appkit's: a new version, Settings' versions, Update now (this app's KIT)
    "addresses",  # a server's address as the form shows it
    "sidebar",    # the stations and Station Server's own pages
    "updates",    # a new version, Update now
    "station",    # a station's page: on air, the running order, Listen, Ready check
    "form",       # Add a station and Edit
    "settings",   # the play log and Settings
    "help",       # Help
    "boot",       # starting up: the poll, and which page to open
)

PAGE = PageScript(JS_DIR, PARTS)
