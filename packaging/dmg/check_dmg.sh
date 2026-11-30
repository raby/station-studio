#!/bin/bash
# Each Mac app's disk image, checked on the build's Mac (each app's
# *-installers.yml), as someone downloading it would use it:
#
#   bash packaging/dmg/check_dmg.sh "Station Studio" STATION_STUDIO \
#     io.github.raby.StationStudio http://127.0.0.1:8001/api/app out/StationStudio-….dmg
#
# 1. Pictures of it as the Finder shows it, light and dark (in dmg-shots/,
#    and printed in the log), for the eye.
# 2. Opened from the disk image, the app asks whether to move into
#    Applications: the question is on screen, in front, and Return (Move
#    and Reopen) moves it. Where the runner won't let a script press keys,
#    this part is only looked at.
# 3. With the answer from the environment instead (<PREFIX>_MOVE=move),
#    the app moves into a folder of the test's own, without the
#    quarantine flag, ejects the disk image, opens again from there with
#    its helper, and quits (station_appkit/macmove.py).
set -euo pipefail

NAME=$1 PREFIX=$2 BUNDLE_ID=$3 STATUS=$4 DMG=$5
SLUG=$(echo "$NAME" | tr '[:upper:] ' '[:lower:]-')   # station-studio
HOME_VAR="${PREFIX}_HOME"
DATA="${!HOME_VAR:-$HOME/.$SLUG}"
SHOTS=dmg-shots
mkdir -p "$SHOTS"

attach() { hdiutil attach "$@" "$DMG" | awk -F'\t' '/\/Volumes\//{print $NF}'; }

running() { pgrep -f "$1/$NAME.app/Contents/MacOS/" >/dev/null; }

log_tail() {
  for f in "$DATA/$SLUG.log" "$HOME/.$SLUG/$SLUG.log"; do echo "--- $f"; tail -40 "$f" 2>/dev/null || true; done
}

# Where a window of `owner` called `title` ("" for any) is: "x,y,w,h", or nothing.
window_rect() {
  python - "$1" "$2" <<'PY' || true
import sys
import Quartz
owner, title = sys.argv[1], sys.argv[2]
wins = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
ours = [w for w in wins if w.get("kCGWindowOwnerName") == owner and (not title or w.get("kCGWindowName") == title)
        and w["kCGWindowBounds"]["Width"] > 100]
if ours:
    b = ours[0]["kCGWindowBounds"]
    print("%d,%d,%d,%d" % (b["X"], b["Y"], b["Width"], b["Height"]))
PY
}

# Whether `owner` is the app in front.
in_front() {
  python - "$1" <<'PY'
import sys
import AppKit
front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
sys.exit(0 if front is not None and front.localizedName() == sys.argv[1] else 1)
PY
}

picture() {  # picture <rect> <name>
  local rect=$1 name=$2
  [ -n "$rect" ] || { echo "no window for $name"; return 0; }
  screencapture -x -R"$rect" "$RUNNER_TEMP/$name.png" || return 0
  sips -s format jpeg -s formatOptions 70 "$RUNNER_TEMP/$name.png" --out "$SHOTS/$name.jpg" >/dev/null || true
  if sips -Z 600 -s format jpeg -s formatOptions 50 "$RUNNER_TEMP/$name.png" --out "$RUNNER_TEMP/$name-small.jpg" >/dev/null; then
    echo "$name-base64-start"; base64 -i "$RUNNER_TEMP/$name-small.jpg" | tr -d '\n'; echo; echo "$name-base64-end"
  fi
}

finder_picture() {  # finder_picture <name>
  local mnt
  mnt=$(attach -noautoopen)
  open "$mnt"; sleep 4
  picture "$(window_rect Finder "$NAME")" "$1"
  hdiutil detach "$mnt" -force >/dev/null || true
  sleep 2
}

up() {  # the moved app's helper answering
  for i in $(seq 1 120); do curl -sf "$STATUS" >/dev/null && return 0; sleep 1; done
  echo "the moved app's helper didn't start"; exit 1
}

quit_app() {  # quit_app <folder it runs from>, once it's open
  for i in 1 2 3 4 5; do  # a just-opened app may not take Quit yet (-1708)
    osascript -e "tell application id \"$BUNDLE_ID\" to quit" && break
    sleep 3
  done
  for i in $(seq 1 30); do running "$1" || break; sleep 1; done
  if running "$1"; then echo "the app didn't quit"; exit 1; fi
}

# ---- 1. As the Finder shows it -------------------------------------------------------
dark() {  # dark true|false: the Mac's Appearance
  osascript -e "tell application \"System Events\" to tell appearance preferences to set dark mode to $1" || true
  sleep 2
}
finder_picture dmg-light
dark true
finder_picture dmg-dark
dark false

MNT=$(attach -nobrowse -readonly -noautoopen)
trap 'pkill -f "$NAME.app/Contents/MacOS/" || true; hdiutil detach "$MNT" -force >/dev/null 2>&1 || true; log_tail' EXIT
echo "mounted at $MNT"; ls -la "$MNT"
test -d "$MNT/$NAME.app" && test -L "$MNT/Applications"
test -f "$MNT/.background.tiff" || test -f "$MNT/.background.png"
test -f "$MNT/.DS_Store"  # where the icons go, and the background
VERSION=$(plutil -extract CFBundleShortVersionString raw "$MNT/$NAME.app/Contents/Info.plist")

# ---- 2. The question ---------------------------------------------------------------------
ASKED="$RUNNER_TEMP/AskedApplications"
mkdir -p "$ASKED"
open --env "${PREFIX}_APPLICATIONS=$ASKED" --env "$HOME_VAR=$DATA" "$MNT/$NAME.app"
rect=""
for i in $(seq 1 90); do rect=$(window_rect "$NAME" ""); [ -n "$rect" ] && break; sleep 1; done
[ -n "$rect" ] || { echo "the question didn't show"; exit 1; }
sleep 1
picture "$rect" question
in_front "$NAME" || { echo "the question isn't in front"; exit 1; }
if osascript -e 'tell application "System Events" to key code 36' 2>"$RUNNER_TEMP/keys.err"; then
  for i in $(seq 1 120); do running "$ASKED" && break; sleep 1; done
  running "$ASKED" || { echo "Return on the question didn't move the app"; exit 1; }
  for i in $(seq 1 30); do [ -d "$MNT" ] || break; sleep 1; done
  if [ -d "$MNT" ]; then echo "the disk image wasn't ejected"; exit 1; fi
  up
  quit_app "$ASKED"
  echo "the question: Return moved it"
  MNT=$(attach -nobrowse -readonly -noautoopen)
else
  echo "::notice::the runner won't let a script press keys ($(cat "$RUNNER_TEMP/keys.err")), so the question was only looked at"
  pkill -f "$MNT/$NAME.app/Contents/MacOS/" || true
  for i in $(seq 1 20); do running "$MNT" || break; sleep 1; done
fi

# ---- 3. Moved, with the answer from the environment ---------------------------------
APPS="$RUNNER_TEMP/Applications"
mkdir -p "$APPS"
open --env "${PREFIX}_MOVE=move" --env "${PREFIX}_APPLICATIONS=$APPS" --env "$HOME_VAR=$DATA" "$MNT/$NAME.app"
for i in $(seq 1 120); do running "$APPS" && break; sleep 1; done
pgrep -fl "$NAME" || true
running "$APPS" || { echo "the moved app didn't open"; exit 1; }
got=$(plutil -extract CFBundleShortVersionString raw "$APPS/$NAME.app/Contents/Info.plist")
[ "$got" = "$VERSION" ] || { echo "moved $got, not $VERSION"; exit 1; }
if xattr -p com.apple.quarantine "$APPS/$NAME.app" 2>/dev/null; then echo "the moved app is still quarantined"; exit 1; fi
for i in $(seq 1 30); do [ -d "$MNT" ] || break; sleep 1; done
if [ -d "$MNT" ]; then echo "the disk image wasn't ejected"; exit 1; fi
up
quit_app "$APPS"
echo "Move to Applications OK"
