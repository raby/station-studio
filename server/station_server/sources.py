"""Where a station's weeks and music come from, as its page says.

A station plays the weeks Station Studio sends (kept in Station Server's
own folder of weeks), the weeks exported to a folder, or one playlist.
Each week names its songs where they are on Station Studio's computer;
here they're found there, or by name in the station's music folders.
"""
from __future__ import annotations

import os
from collections import Counter
from datetime import datetime
from pathlib import Path

from station_server.weeks import week_files


def shown(path: Path) -> str:
    """A path as the page shows it: the home folder as ~."""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _within(path: Path, folder: Path | None) -> bool:
    if folder is None:
        return False
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def _same(a: Path, b: Path) -> bool:
    try:
        return a == b or a.resolve() == b.resolve()
    except OSError:
        return False


def weeks_source(playlist: str, studio_weeks: Path | None, now_file: Path | None,
                 upcoming: tuple[Path, datetime] | None) -> dict | None:
    """Where the station's playlist comes from, and the weeks it has:
    the one playing now (`now_file`), the next (`upcoming`: when it goes
    on) and any after it, not those before. "none" when it has no playlist
    yet (Station Studio may yet send its weeks)."""
    if not playlist.strip():
        return {"kind": "none"}
    p = Path(playlist).expanduser()
    if not p.exists():
        return {"kind": "missing", "where": shown(p)}
    if not p.is_dir():
        return {"kind": "file", "where": shown(p)}
    files = sorted(week_files(p).values())
    # Only a week in this folder is playing now (not one from the folder it
    # played before Edit › Station changed it, which applies next time on air).
    here = now_file is not None and _same(now_file.parent, p)
    now_week = next((n for n, f in files if here and f.name == now_file.name), None)
    weeks = []
    for number, f in files:
        if now_week is not None and number < now_week:
            continue
        week = {"week": number, "now": number == now_week}
        if upcoming and here and f.name == upcoming[0].name:
            week["at"] = upcoming[1].isoformat(timespec="minutes")
        weeks.append(week)
    return {"kind": "studio" if _within(p, studio_weeks) else "exports", "where": shown(p),
            "weeks": weeks}


# Where drives are mounted, and how deep a drive's own folder is there
# (/Volumes/Music, /mnt/music, /media/rob/Music, /run/media/rob/Music).
_MOUNTS = {"volumes": 2, "mnt": 2, "media": 3, "run": 4}


def _vague(folder: Path) -> bool:
    """Too broad to tell anyone where the music is: the top of a drive,
    the home folder or above it, or where drives are mounted."""
    if len(folder.parts) <= 1:
        return True
    home = Path.home()
    if folder == home or folder in home.parents:
        return True
    top = folder.parts[1].lower()
    return top in _MOUNTS and len(folder.parts) <= _MOUNTS[top]


def _places(folders: list[Path]) -> Counter:
    """The folders the songs are in, as few as tell where they are: the one
    they share, unless that's vague, then each folder one level below it,
    narrowed the same way."""
    try:
        common: Path | None = Path(os.path.commonpath(folders))
    except ValueError:  # on different drives (Windows)
        common = None
    if common is not None and not _vague(common):
        return Counter({common: len(folders)})
    depth = len(common.parts) + 1 if common is not None else 1
    groups: dict[Path, list[Path]] = {}
    for f in folders:
        groups.setdefault(Path(*f.parts[:depth]), []).append(f)
    if len(groups) == 1:  # can't be told apart further (songs at the top of a drive, say)
        return Counter({common or next(iter(groups)): len(folders)})
    out = Counter()
    for members in groups.values():
        out.update(_places(members))
    return out


def music_places(paths: list[Path | None], limit: int = 3) -> dict | None:
    """Where the playlist's songs are found on this computer: the folder
    they share or, when they're in more than one place, the biggest few
    (`more` counts the rest). None when none are found."""
    folders = [Path(p).parent for p in paths if p]
    if not folders:
        return None
    ranked = _places(folders).most_common()
    return {"places": [{"folder": shown(f), "count": n} for f, n in ranked[:limit]],
            "more": len(ranked) - limit if len(ranked) > limit else 0}
