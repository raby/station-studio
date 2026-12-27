"""The page's script, /app.js: one file per part of the page (static/js/,
below), served joined in this order, with /app.js.map back to them
(station_appkit.pagescript, which Station Server's page uses too). The
page's tests and help.js use the parts' names as well.
"""
from __future__ import annotations

from pathlib import Path

from station_appkit.pagescript import PageScript

JS_DIR = Path(__file__).parent / "static" / "js"

# In the order they run. Each part's top-level code runs as the page
# loads, so a part that uses another's names as it loads comes after it.
PARTS = (
    "core",        # small helpers, the player's state
    "appkit/helpers",  # station_appkit's, as in every Station app's page: el(), icon()
    "appkit/updates",  # station_appkit's: a new version, Settings' versions, Update now (this app's KIT)
    "library",     # the music library and moving between views
    "playlists",   # a playlist, making your own, a song's menu
    "upnext",      # Up Next
    "radio",       # Radio: your stations, the schedule, recently played
    "home",        # Home and Discover
    "tuner",       # the tuner, and finding stations
    "globe",       # the world globe
    "recordings",  # the Recordings page
    "clock",       # the clock and alarms, an alarm going off, night mode
    "ambient",     # ambient mode
    "recorder",    # recording the radio
    "addmusic",    # adding music
    "settings",    # Settings
    "sound",       # volume levelling, the sound wave
    "playback",    # playing, crossfading, remembering where you were
    "wiring",      # the buttons, keys and controls that work on every view
    "desktop",     # the mini player, the Mac window, installing, the Dock menu
    "commands",    # what the page is asked to do: the server's inbox, Dock and Mac menus
    "extras",      # the play log, sleep timer, telling the phone what's playing
    "boot",        # starting up
)

PAGE = PageScript(JS_DIR, PARTS)
