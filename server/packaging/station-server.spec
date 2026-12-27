# PyInstaller recipe for the Mac and Windows downloads: Station Server with
# its own Python and its own ffmpeg, so it installs without a terminal.
#
#   uv sync --locked --no-editable --package station-server --group installer   (from the repo root)
#   (put an ffmpeg build at packaging/ffmpeg/ffmpeg or ffmpeg.exe)
#   pyinstaller packaging/station-server.spec
#
# Makes dist/Station Server.app (Mac) or dist/Station Server/ (Windows),
# which .github/workflows/server-installers.yml turns into a .dmg or a
# setup .exe.
import sys
import tomllib
from pathlib import Path

import station_appkit

HERE = Path(SPECPATH)
# station_appkit's parts of the page (its helpers and new-version UI): a
# data folder of its, which PyInstaller doesn't bring with the code.
KIT_PAGE = Path(station_appkit.__file__).parent / "page"
ROOT = HERE.parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
STATIC = ROOT / "station_server" / "static"
NAME = "Station Server"
HELPER = "station-server-helper"  # keep in step with desktop.MAC_HELPER
MAC = sys.platform == "darwin"
FFMPEG = HERE / "ffmpeg" / ("ffmpeg" if sys.platform != "win32" else "ffmpeg.exe")
FFMPEG_LICENSE = HERE / "ffmpeg" / "LICENSE.txt"

a = Analysis(
    [str(HERE / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[(str(FFMPEG), "ffmpeg")] if FFMPEG.is_file() else [],
    # The changelog is Help › What's new.
    datas=[(str(STATIC), "station_server/static"), (str(KIT_PAGE), "station_appkit/page"),
           (str(ROOT / "LICENSE"), "."),
           (str(ROOT / "CHANGELOG.md"), "station_server")]
          + ([(str(FFMPEG_LICENSE), "ffmpeg")] if FFMPEG_LICENSE.is_file() else []),
    excludes=["tkinter", "unittest", "pydoc", "test"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,  # no terminal window: Station Server's own window is the UI
    argv_emulation=MAC,  # station-server: links arrive as arguments
    icon=str(STATIC / ("icon.icns" if MAC else "icon.ico")),
)
# On the Mac, the app the Finder opens is Station Server's window, with its
# Dock icon and menus (macwindow.py), and this helper runs Station Server,
# so closing the window leaves the stations on air. Start at login runs
# only the helper.
helper = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=HELPER,
    console=False,
) if MAC else None
coll = COLLECT(exe, *([helper] if helper else []), a.binaries, a.datas, name=NAME)

if MAC:
    app = BUNDLE(
        coll,
        name=f"{NAME}.app",
        icon=str(STATIC / "icon.icns"),
        bundle_identifier="io.github.raby.StationServer",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            # macOS 11, as Station Studio and Player (checked after each
            # build: the bundled ffmpeg is built for it too).
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            # macOS 15+ asks before the app reaches other devices on the
            # network: the router (port forwarding) and the station's DNAS.
            "NSLocalNetworkUsageDescription": "Station Server talks to your router to open each station's port "
                                              "for listeners, and to stream servers on this network.",
            # station-server://start, from the installed app's window when
            # Station Server isn't running (see __main__.URL_SCHEME).
            "CFBundleURLTypes": [{"CFBundleURLName": "io.github.raby.StationServer",
                                  "CFBundleURLSchemes": ["station-server"]}],
        },
    )
