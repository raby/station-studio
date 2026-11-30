# The disk image of each downloaded Mac app (Station Studio, Station
# Player, Station Server), for dmgbuild (https://dmgbuild.readthedocs.io),
# as each app's *-installers.yml makes it:
#
#   dmgbuild -s packaging/dmg/settings.py -D app="build/dist/Station Studio.app" \
#     -D background="$PWD/packaging/dmg/background.png" "Station Studio" out/StationStudio-….dmg
#
# Opened, it shows the app and the Applications folder side by side over
# a background with an arrow from one to the other, and what to do
# (make_background.py draws it; background@2x.png beside it is used on
# Retina screens). The icons sit where the background expects them.
# The app is at the top of the disk image, as the updater
# (station_appkit.selfupdate.mac_unpack) expects.
import os.path
import plistlib

app = defines["app"]  # noqa: F821 - dmgbuild's -D values
name = os.path.basename(app)

format = "UDZO"
files = [app]
symlinks = {"Applications": "/Applications"}
hide_extensions = [name]

with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
    _icon = plistlib.load(f).get("CFBundleIconFile", "")
if _icon:
    icon = os.path.join(app, "Contents", "Resources", _icon if _icon.endswith(".icns") else _icon + ".icns")

background = defines["background"]  # noqa: F821
window_rect = ((200, 140), (600, 400))  # as wide and high as the background
default_view = "icon-view"
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
show_icon_preview = False
arrange_by = None
icon_size = 128
text_size = 13
# Centres of the icons, in the background's points (make_background.py).
icon_locations = {name: (150, 180), "Applications": (450, 180)}
