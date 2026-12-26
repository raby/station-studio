# Changelog

All notable changes are listed here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
this project uses semantic versioning.

## [Unreleased]

## [1.34.0] - 2026-12-26

When the downloaded app can't start, it says why; and from pip or Docker, exports go in the data folder.

### Fixed

- When the downloaded app can't start (the copy of the database before
  an update can't be made, the database can't be updated, or something
  else has its port), it says why in a dialog, with where its log is,
  instead of only in the log, also when it starts at login or after
  Update now. On a Mac, where the app starts a helper, that's said as
  soon as the helper stops, not after waiting out a minute or more.
- Run from pip (`station-studio serve`, and the other commands) or in
  Docker, Station Studio saves exports in its data folder's `exports/`,
  as the downloaded app does, where Station Player and Station Server
  find them. It used to make an `out` folder in whichever folder it was
  started from (in Docker, outside the data volume, so they were lost
  with the container). Exports saved there before stay where they are:
  `serve` says where, when it's started from that folder. If Station
  Player or Station Server played weeks from that folder, choose the new
  one in them, or they'll stop getting new weeks.

## [1.33.0] - 2026-12-18

Settings starts with General, as in Station Player and Station Server.

### Changed

- Settings starts with General, which holds Appearance as well as this
  version, updates, Start at login and the window of its own: it was App,
  with Appearance a card of its own above it. Station Player and Station
  Server have General first too.

## [1.32.0] - 2026-12-13

Dark by default, and Every week by itself says which week comes next and when.

### Changed

- Dark is the default appearance. A new install opens dark, as does one
  whose saved settings don't name an appearance. One whose settings do
  keeps it: settings saved since appearances came in name one, Match the
  computer unless another was chosen. Settings › Appearance changes it.
- Every week by itself (now without its comma) says what comes next:
  which week it'll make and when, and, for a schedule on a Sunday or a
  Monday, the days that week plays. Midweek that depends on what Station
  Server's done lately, so it says the week goes on air at Station
  Server's next week start.

### Security

- The web UI's SvelteKit (2.70.4), its static adapter (3.0.11) and the
  cookie library under it (0.7) are updated, clearing four npm
  advisories. Four left need SvelteKit 3; they're about running a
  SvelteKit server (remote functions, form actions, prerendered pages),
  which Studio's web UI doesn't do: it's built as plain files.

## [1.31.0] - 2026-12-05

Back up everything in Studio as one file, and restore it here or on another computer.

### Added

- Settings › Backup: download a backup of everything in Studio (its
  stations, their songs and weeks, schedules and settings) as one file,
  and restore from one, on this computer or another. Restoring says
  what's in the backup first, and saves what's here as a backup before
  replacing it, so it can be undone. Your email password is left out
  unless you tick Include passwords (`--passwords` from a terminal).
  `station-studio restore` does the same from a terminal.

### Changed

- `station-studio backup` writes the same backup as Settings › Backup (a
  .zip of Studio's database, made safely while Studio runs), in place of
  a .tar.gz of the whole data folder.

## [1.30.0] - 2026-12-02

Scheduled weeks can now email you the week, and tell your phone how it went.

### Added

- Every week, by itself can email you each week it makes: the week's
  iTunes XML attached, with a short summary (its songs by source, where
  it was exported, what Station Server said, anything that went wrong).
  Set up your own email account once in Settings › Email (for Gmail or
  iCloud, an app password; common accounts' servers fill themselves in),
  then tick Email it on the station's page. Send a test checks it
  reaches you.
- Every week, by itself can tell your phone how each week went, through
  the free ntfy app as Station Server's alerts do: a notification when
  the week was made and sent, and a high-priority one saying what went
  wrong when it wasn't. Put your ntfy topic in Settings › Phone (Make up a
  topic name makes one), then tick Tell my phone how it went.

## [1.29.0] - 2026-12-01

Each station's next week can now be made by itself, at a day and time you choose.

### Added

- Every week, by itself: on a station's page, choose a day and time
  (Sunday at 19:00, say) and Station Studio makes the station's next
  week then, exports it to the exports folder, and if you like sends it
  to Station Server. It makes the week after the newest one, or the week
  after the one Station Server has on air; a week that's there already
  isn't made again, so nothing edited is replaced, but it's still
  exported and sent. A time missed while Station Studio wasn't
  running (the computer asleep or off) runs as soon as it next starts.
  Each run is listed on the station's page with anything that went
  wrong, and Run it now makes the next week straight away.

## [1.28.0] - 2026-12-01

Opened from its disk image, the Mac app offers to move itself into Applications.

### Added

- On a Mac, opening Station Studio from its disk image or the Downloads folder
  asks whether to move it into Applications, as most Mac apps do: Move
  and Reopen puts it there (replacing an older copy, which goes in the
  Trash), ejects the disk image and opens it again from Applications.
  Station Studio's app menu has Move to Applications… for later.
- Until it's moved, a new version's note offers Move to Applications in
  place of Update now, which couldn't work from the disk image.

### Changed

- The Mac disk image shows the app and the Applications folder side by
  side, with an arrow from one to the other and what to do.

## [1.27.0] - 2026-11-30

Choose light, dark or match the computer, in Settings › Appearance.

### Added

- Settings › Appearance: Station Studio can match the computer (as
  before, and still the default), or always be light or always dark. It's
  kept with the app, so its own window and a browser tab agree, and it
  applies before the page is drawn, with no flash of the other colours.

## [1.26.0] - 2026-11-28

No page asks you to type a command any more: a welcome shows a new
install its first steps, and buttons stand where commands were. A rule
a station's template sets now keeps its value, and `station-studio
generate` makes the same weeks as the app.

### Added

- A welcome on the Stations page until a station has its first week:
  three steps (import your music, pick a station, generate its weeks),
  with buttons to Source pools and New station.
- Rebuild the layout, in the visualiser: makes a station's layout again
  from its rules, after asking. It's offered when the saved layout
  couldn't be used, and when a layout has no sections.

### Changed

- No page asks you to type a command any more. Where one did, there's a
  button or plain words instead: Try again when Station Studio isn't
  answering, the welcome when there are no stations, Generate week 1 on
  a new station, and Rebuild the layout in the visualiser. Resetting a
  rule says which value it puts back.

### Fixed

- A rule that a station's template sets (the starter's "Cross pool
  dedup sources", say) keeps the template's value:
  - Reset to default puts it back. Before, Reset went to Station
    Studio's own default and the template's value never came back.
  - A value already lost that way is back by itself.
  - A station made with Fork station keeps it too; before, forks
    ignored it. Saving a station in its form no longer drops it.
  - It now shows as the station's default rather than as overridden.
  - If you'd deleted the pool it names, generating now says so: remove
    the pool from the rule to carry on.
- `station-studio generate` on the command line now generates as the
  app does:
  - Without `--seed`, it works for stations with randomness on (the
    starter, Stateful Starter and Rebirth Radio): a new week gets a new
    seed, and regenerating a week reuses its own. It used to stop with
    "rng='on' template requires a seed". It prints the seed it used.
  - It applies a station's cross-pool dedup. It used to ignore it, so
    the starter could get tracks its reference pool rules out.

## [1.25.0] - 2026-11-27

Every release now says what it changes: on GitHub, and from the next
release on, under What's new in the update notice. Released with
Station Player 0.27.0, Station Server 0.26.0 and station-appkit 1.3.0,
which all three need.

### Added

- Each release's notes on GitHub start with what it changes, taken
  from this changelog. Station Player and Station Server have
  changelogs of their own now (player/CHANGELOG.md, server/CHANGELOG.md),
  and Station Server's Help › What's new is built from its changelog.
  station-appkit 1.3.0 reads them.
- When a new version is out, What's new under the notice says what it
  changes (and what any versions in between changed), from its release
  notes, instead of linking to the release page. Station Player and
  Station Server show it the same way.

## [1.24.0] - 2026-11-27

Each app's Help can now report a problem, with the details filled in.
Released with Station Player 0.26.0, Station Server 0.25.0 and
station-appkit 1.2.0, which all three need.

### Added

- Help › **Report a problem**: a button that opens a new GitHub issue
  with this copy's version, how it was installed and your computer
  already filled in, and where Station Studio's log file is (or that
  it logs to the terminal it was started from). Station Player's Help
  and Station Server's Help › Getting started have the same.
  station-appkit 1.2.0 holds the shared part.

## [1.23.0] - 2026-11-24

Station Studio, Station Player and Station Server now say what the
other two are for, and open each other. Released with Station Player
0.25.0 and Station Server 0.24.0, which need to go out together for
their Open buttons to work.

### Added

- Help has **The other Station apps**: what Station Player and Station
  Server are for, buttons that open them when they're installed on
  the same computer, and a link to the docs site's new **Which app do
  I need?** page. Station Player's and Station Server's Help have the
  same. A `station-studio://open` link opens Station Studio as its
  icon does (`station-studio://start` still starts it without a
  window).

## [1.22.0] - 2026-11-23

Source pools and a station's weeks can be sorted, as a user asked:
the pool you imported last, or the week you generated last, is one
click from the top.

### Added

- Source pools can be sorted by any column: click a heading. Last
  imported puts the newest first in one click (a second click, the
  oldest), and pools never imported stay at the bottom either way.
  The list keeps your choice next time, on Source pools and on a
  station's page alike. Names sort as you'd read them, ignoring case.
- A station's generated weeks can be sorted the same way: Generated
  puts the most recently generated first, to find what you just
  regenerated. They're in week order until you choose.

## [1.21.0] - 2026-11-22

A security fix and a safer update: other websites can no longer drive
Station Studio through your browser, Docker publishes it on this computer
only, and an update copies the database before changing it. Released with
station-appkit 1.1.2.

### Security

- Other websites can't drive Station Studio through your browser. It
  had no guard of its own (only the app's own controls, such as Quit
  and Update now, did):
  a page open in the same browser could make it delete exports, roll
  back a playlist or send a week to Station Server, and one using DNS
  rebinding could read and change everything. Now, as in Station Player
  and Station Server, it answers only at this computer's own address,
  and only its own pages can make changes. curl and scripts work as
  before.

### Added

- Before an update changes Station Studio's database, a copy of it is
  saved in the data folder's `backups/` (`before-update-<date>-<time>.db`,
  the last 3 kept), so an update gone wrong has a way back. If the copy
  can't be made, the database isn't updated either, and Studio says why.

### Changed

- To open Station Studio from other computers (in Docker on a NAS, or
  `serve --host 0.0.0.0`), list the names or addresses they'll use in
  `STATION_STUDIO_ALLOWED_HOSTS` (comma-separated, or `*` for any).
  Without it they get a page saying so, and `serve` says so when it
  starts.
- `docker compose up` publishes Station Studio on this computer only
  (`127.0.0.1:8001`), not on every network address: with no login,
  anyone on the same network could change or delete stations.
  `docker-compose.yml` says what to change to open it to other
  computers on a network you trust.

### Fixed

- Station Studio closes the database connections and web responses it
  has finished with, rather than leaving them for Python to tidy up:
  in the import, generate and export commands, start-up seeding, the
  Station Server link when Station Server answers with an error, and
  the check on what's answering on Studio's port. station-appkit 1.1.2
  does the same in the update check and the updater. Nothing changes
  that you'd see; running the tests on Python 3.14, which flags each
  one, found them.
- Python 3.11, the oldest version Station Studio supports, is now
  tested on every change, alongside the newest (3.14). The PyPI page
  lists 3.11 to 3.14, and the tutorial no longer says 3.12 is needed.

## [1.20.3] - 2026-11-21

### Fixed

- Upgrading Station Studio with pip brings station-appkit 1.1.1 along.
  1.20.2 needs it for Show in Finder but asked only for 1.1, so a pip
  upgrade could keep 1.1.0 and `station-studio app` stopped at start with
  an ImportError. The downloaded apps weren't affected. Station Player
  and Station Server ask for 1.1.1 too, and a test now keeps all three
  apps' requirement at the appkit in this repo.

## [1.20.2] - 2026-11-20

Two fixes from a tester's first weeks with the Mac app: downloading a
week's playlist, and finding the ones exported to disk. Released with
station-appkit 1.1.1, which carries the Mac window's part.

### Added

- **Where exports go:** Settings › Exports shows the folder Export to disk
  writes to (the one Station Player and Station Server read), and in the
  app **Show in Finder** (or File Explorer) opens it. After Export to
  disk, Show in Finder points at the file it wrote.

### Fixed

- **Download iTunes XML in the Mac app** saves the playlist to your
  Downloads folder (and shows it in the Finder) instead of filling the
  window with the XML, which left no way back but quitting.
- If the Mac app's window ever shows something other than the app, the
  Go menu (and the other menus) bring the app back instead of doing
  nothing. Both are in station-appkit 1.1.1, so Station Player's and
  Station Server's Mac windows get them in their next releases (Station
  Server's play log Download CSV had the same trouble).

## [1.20.1] - 2026-11-08

Fixes to start at login and the log file, shared now with Station Player
0.24.1 and Station Server 0.23.1 (released alongside, with station-appkit
1.1.0).

### Fixed

- **Start at login and the log file are one copy too** (station-appkit
  1.1), so all three apps now do what the best of them did:
  - Station Player won't turn on start at login from the disk image
    (where it would be gone after a restart), as Station Studio and
    Station Server already didn't.
  - Station Server's Linux autostart entry quotes paths with quotes, `$`
    or `%` properly (Station Player's quoting, now everyone's).
  - All three downloaded apps bring a start at login made by a copy
    since moved (or an older version) up to date when they start: Studio
    didn't, and Server only did on the Mac.
  - Station Server no longer borrows Station Player's private code for the
    Windows Run key.
  - The log files are all kept the same way (2 MB, two old ones kept),
    with the part of the app each line came from.
- A test checks each app's names against its packaging: the downloads
  Update now looks for, the Mac app's helper, and the release tags.

## [1.20.0] - 2026-11-08

Mostly under the hood: the same Station Studio, built from locked
dependencies and sharing its update check, Update now and window with
Station Player 0.24.0 and Station Server 0.23.0 (released alongside).
A `pip install station-studio` now also installs station-appkit.

### Changed

- The new-version check, Update now and the app window are one copy for
  all three apps: **station-appkit** (`appkit/`), instead of three that
  had drifted apart. What each copy had learned, all three now do:
  - Station Player tried again a day after a check that couldn't reach
    GitHub; now, as Station Studio did, an hour after.
  - Station Player's browser window no longer inherits the downloaded
    app's own library paths (Station Studio's fix).
  - After an update, the Mac window reopens as a new app, so macOS opens
    the new version (Station Server's fix).
  - An installed app window (Install as an app) opens on any port it
    was installed from, but never for a link deeper in.
  - A download that stops part-way leaves no half file behind.
- All three apps now depend on station-appkit (standard library only);
  each app's PyPI release puts it on PyPI when it isn't there yet.
- The tests use httpx2, the maintained fork of httpx that Starlette
  (and so FastAPI's test client) now asks for, instead of plain httpx,
  which it warned is deprecated. A Starlette deprecation warning now
  fails the tests, so the monthly dependency upgrade shows the next one
  while it's still a warning.
- Every Python package all three apps are built, tested and shipped
  with is pinned in `uv.lock` (versions and hashes). CI, the Mac and
  Windows apps and the Docker image all install from it, so a release
  ships the versions its pull request was tested with, not whatever was
  newest on the day it was built. `make install` now uses
  [uv](https://docs.astral.sh/uv/); `requirements.txt` and
  `requirements-dev.txt` are gone (the dev tools are dependency groups
  in `pyproject.toml`). The PyPI packages still ask for ranges.
- The Docker image is built and checked on pull requests that change
  what goes into it, not only after merging.
- A fresh `DESIGN.md` describes how Station Studio, Station Player and
  Station Server are put together and the rules they keep. The old one,
  the project's 16,000-line running log, is kept unchanged as
  `docs/history/design-log.md`; section numbers in code comments point
  into it.
- The docs site has Station Player and Station Server tabs, and a Design
  page under Architecture.
- `README.md` and `CONTRIBUTING.md` are up to date: eight strategies,
  what ships today, how a slice happens now, and how each app is
  released.

## [1.19.0] - 2026-11-06

### Added

- **Change a song just this week.** On a week's page, one song can be
  changed for that week only, and stays changed when the week is
  regenerated: every other song plays as the rules play it, and later
  weeks don't shift.
  - **Swap song:** pick the song in the rule panel and choose *Swap
    song, just this week*. Search the station's songs (its rule's pool
    first); songs already in the week say where they play.
  - **Its rule, just this song:** changing a song's rule in the rule
    panel now asks *Every week* or *Just this song*. The choice made
    last time is offered first.
  - Each change, and each Undo, is saved at once as a new version of
    the week with a note saying what changed (shown in the version
    picker), so Rollback undoes it too.
  - **This week only** lists the week's changes above its songs, each
    with an Undo; changed songs say *just this week*, in the list and
    the table.
  - Previews of queued rule changes include the week's changes, and the
    edit bar says when saving would drop one. Regenerating says which
    it kept and which no longer fit. The station editor's preview of a
    generated week shows its changes too.
- **In the API:** `GET/POST /api/playlists/{id}/changes`,
  `DELETE /api/playlists/{id}/changes/{change_id}`, and a search of a
  station's songs, `GET /api/stations/{slug}/songs`.
- Changes follow their rule when the station's rules are moved, added
  or removed in the editor. A change that can't be made when the week
  is generated (its rule became another kind, its song left the
  library) is dropped, and the generation says which and why
  (`week_changes_dropped`; the CLI prints it).
- A week's versions say what made them when it wasn't a generation
  (`note`: "Rolled back to version 2", a just-this-week change). The
  trace says its `version_no` and `note`.
- The preview job takes a week's changes (`week_changes`) to make in
  the preview.

### Changed

- Rollback makes the week's just-this-week changes those of the
  version rolled back to.
- **A week's versions take far less room.** Their songs are stored
  compressed: a Rebirth Radio version is about 0.5 MB instead of
  16.7 MB. Versions written before stay as they are and read the same.
  Listing a week's versions, or finding its current one, no longer
  loads every version's songs, so a week with a long history opens
  faster.

### Fixed

- **Regenerating a week with mixes changed its mixes every time**, even
  with the same seed: it counted its own earlier version's mixes as
  recently played. A past week's mixes also depended on the weeks after
  it. Now only the weeks before a week count, so regenerating gives the
  same mixes, and a week's preview matches it.

## [1.18.0] - 2026-11-06

### Added

- **Drag songs to change when they play.** In the song list (the
  station editor's Songs tab, and a week's page), drag a song by its
  grip, a run of songs (Shift-click to select them), or a whole
  section, and it's queued to play there in every week. It works from
  the keyboard too: Space to pick up, the arrows to choose, Space to
  drop. Dropped over the line between two sections, a song just joins
  the other one. The songs moved say **moved**; ones only shifted along
  aren't marked.
- **On a station built from a repeating day** (or other row), a move is
  made in every day, and the list says so: each day's first song says
  which day it is, and what you're moving is marked on every day. That
  includes Rebirth Classics, whose one section repeats for every day,
  and stations whose days have sections with macros (a macro moves
  whole).
- **Moving rules to play somewhere else**, under that: two new edits in
  the save batch, `moveRules` and `moveSection`, reorder a station's
  rules (`flat_slots`, or a repeating row's `row_template`), and the
  sections follow. The editor's preview does the same, checked against
  the same cases as the server. Undo and a song's Revert follow rules
  through a move.
- **A song's Revert now works on stations built from a repeating row**
  too (it only found a flat station's rules).

### Fixed

- **Queued changes left by a newer version of the app** could replay on
  the wrong rules: an edit this version didn't know was skipped, and the
  ones after it, made on top of it, were kept. Now the queue stops
  there.

## [1.17.0] - 2026-11-01

### Added

- **Undo each queued change in the station editor.** With Preview songs
  on, the changes you've queued are listed above the songs in plain
  words ("Moved The day, rule 2 to Evening, rule 1"), each with an
  Undo, as on week pages. Before, the editor could discard them all or
  revert a song's rule on the Slots tab. Renames and reorders, which
  change no songs, show there too.
- **Undoing a change that later ones build on asks first.** Say you
  remove a rule and then resize the one that's now first: undoing the
  remove would make that resize land on another rule, so you're shown
  it and asked to undo both. The same on week pages, for a song's
  Revert, and for dropping a change a save failed on.
- After an Undo, focus moves to the next change's Undo (or, after the
  last, to the preview's tab), and the undone change is announced.

### Changed

- The editor's save button counts changes as the list does ("Save 2
  changes"): a change made to identical rules too is one.

### Fixed

- **A song's Revert (Slots tab) was beside the wrong song.** It took a
  song's number in the week for its rule's place, so it showed beside
  the song before the changed one (and only if that one had changed
  too), and undid the change to the next rule along from the song you
  clicked. It now goes by the song's rule, follows rules along as others
  are added or removed ahead of them, and on a song a change took out
  of the week undoes that change.
- **Undoing a change on a week page could change another rule.** An
  edit queued after a rule was removed, or after one was retyped, stayed
  queued and would have changed the wrong rule or failed to save.
- **Dropping a change a save failed on saved the rest to the wrong
  rules** when they were built on it ("Drop & continue" in the editor,
  "Drop that change and save the rest" on week pages). Those go too
  now, once you've said yes.
- **The Slots tab works with a screen reader.** Each row was itself a
  "button" with the Revert button inside it, which assistive technology
  can't use, and wasn't a list item. Now each song is a button and
  Revert sits beside it. Revert and "+ added" are easier to read on the
  tinted rows. A song taken out of the week no longer jumps to a
  different song when clicked.

## [1.16.0] - 2026-11-01

### Added

- **A song opens its rule beside the list.** In the station editor, with
  Preview songs on, clicking a song opens its rule's panel at the top of
  the preview column (and lights up its block), so the songs stay in view
  while you change it; the song is marked and the others from that rule
  highlighted. Clicking a block opens its panel there too. The column now
  stays on screen as the blocks scroll, and is as tall as the window.
  With the preview off the panel is on the window's edge, as before.

### Fixed

- **The editor's blocks and rule panel show your queued changes.** With
  Preview songs on they showed the saved station: apply a change and the
  panel still showed the old rule (beside a song list showing the new
  one), and a block added by a queued change never appeared. Edits are
  now made against what's on screen, so one after a queued change that
  moved blocks lands where you meant.
- Cancelling "turn Preview songs off" left the box unticked though the
  preview stayed on.
- Closing a rule's panel from the keyboard puts focus back on the song or
  block that opened it.

## [1.15.0] - 2026-11-01

### Added

- **Songs beside the blocks in the station editor.** With the preview
  on, its column shows the week as songs, like a week page's song list:
  grouped by section, each with its rule in plain words and why it's
  there, with search, and with the songs your queued changes alter
  marked (and "Only changed songs"). Click a song and its block lights
  up on the canvas. The old one-row-per-slot list, with its revert
  buttons, is the **Slots** tab beside it; the choice is remembered for
  each station.
- The preview checkbox now says what it gives you: **Preview songs**.

### Fixed

- Opening a station's editor with its preview off threw away changes
  queued on one of its week pages (they share the queue). It now opens
  with the preview on and keeps them.

## [1.14.2] - 2026-10-31

### Changed

- **One look for the main button everywhere.** Sixteen screens each
  drew their own: corners of 8px or 4px, eight different paddings, two
  weights, and several that didn't change at all on hover. They now
  share the theme's main button (accent colour, 8px corners, darker on
  hover), and secondary buttons such as Cancel, Discard and Reset use
  the theme's secondary one. The empty station's big "Generate week 1"
  and the narrow-screen notice's large tap target keep their size.
- A button's own style now always decides its hover: the app-wide grey
  hover can no longer override it (the cause of the unreadable Rules
  page buttons fixed in 1.14.1). Buttons that had leaned on it now have
  a hover of their own: the pool form's tabs and links, "Show macros",
  "Change how it picks", the chip lists' Add, and the song list's Clear
  and Undo. A pool's Delete now shows red on hover too.
- The dialog's buttons keep their amber focus ring, and Pool import
  only shows the waiting cursor while it's actually importing.

## [1.14.1] - 2026-10-30

### Fixed

- **Buttons on a station's Rules page stay readable on hover.** Save
  and Add went white on light grey (light mode) or dark on dark grey
  (dark mode), contrast about 1.3:1: the app-wide hover style beat
  theirs. The Station Server buttons only escaped by stylesheet order,
  so they now set their own hover colour too. A new e2e check hovers
  every accent button on every page, in light and dark, and fails
  below 4.5:1 contrast.

## [1.14.0] - 2026-10-30

### Added

- **Change every identical rule at once.** When the rule you're
  changing has exact copies elsewhere in the station (the starter has
  21 identical "7 × weighted" macros, one per segment), the rule panel
  offers **Also change the 20 other rules just like this one (N songs
  a week)**. Tick it, and a settings change or a change of how it picks
  goes to all of them. "Just like" means the same kind of rule with the
  same settings: a macro matches macros, a single slot matches single
  slots, and a slot inside a macro never matches. It's unticked each
  time you pick a rule. On a week's page it's one change in the list
  ("…, and the 20 rules just like it"), undone with one Undo. In the station editor they queue with
  live preview on; otherwise they save together in one batch, all or
  nothing.

### Fixed

- The rule panel's Save / Apply / Change rule / Move buttons went
  white-on-light-grey when hovered (the app-wide hover style won).

## [1.13.1] - 2026-10-30

### Changed

- **The rule panel speaks plainly** (on a week's page and in the
  station editor). It opens with the rule in words ("Shuffled from POP,
  no artist twice in 10"); says where it is ("Rule 2 of every day",
  "Slot 4", "7 songs, one rule") with the template's address on hover;
  names strategies the way you'd say them, engine name in brackets
  ("Shuffled (weighted)"); and labels settings by what they do ("No
  artist twice in", "Only songs also in", "Not reused for (weeks)").
  Gone: "Atomic block", "row_idx=0, block_idx=1", "per-block positive
  filter", "expanded blocks". On the week page the button that queues a
  change says **Apply**, since the bar's **Save changes** is what saves.
- A rule's number is the same in the panel ("Rule 2 of 3 in this
  section") and in the list of queued changes ("Evening, rule 2").
- Rules in words use the station's own defaults: a shuffled rule that
  doesn't set its artist window says the station's
  `artist_dedup_window`, not always 10, and a mix says the station's
  `mix_exclusion_weeks`.

## [1.13.0] - 2026-10-30

### Added

- **Search in the Songs view.** One box finds songs by title, artist,
  the rule in words ("NIGHT", "Shuffled"), the macro or the section;
  every word has to match somewhere. While you're previewing a change,
  **Only changed songs** shows just the ones that move. The search is
  kept while the preview comes and goes.

### Changed

- **The first change to a rule previews sooner.** The week under the
  saved rules, which a change is compared with, is now worked out as
  soon as you open a song's rule, not after your first change. If it's
  done by the time you change something (usually: it takes a few
  seconds on a 168-song week), your change needs one preview instead
  of two. A change made while it's still running waits for it instead
  of starting over.

## [1.12.0] - 2026-10-30

### Added

- **Regenerate the later weeks too.** After you save a rule change on a
  week's page, the bar says which later weeks were made with the old
  rules and offers **Regenerate this week and the N after**. They're
  remade one at a time, in order, with progress; if one fails it
  stops there and says which. When they're done, the page says so.

### Fixed

- **Regenerating a past week keeps its place in the station's
  sequences.** On stations with persistent cursors, a regenerate used
  to start from where the latest week left the cursors and then move
  them on again, so the week came out different and every later new
  week skipped ahead. Each generation now records the cursor positions
  it started from. Regenerating a week starts from those, and only the
  latest week moves the live cursors. Previews of a past week use the
  same positions, so they match. Weeks generated before this version
  have no record, so a past one still starts from the live cursors (it
  no longer moves them), and the latest one is moved on once more when
  regenerated. From then on, every week is recorded.
- Regenerating a week of an `rng: on` station without a seed reuses
  the week's own seed (on both `/generate` and `/jobs/generate`); a week
  made before the station was `rng: on` uses its week number, as its
  preview does, so the preview shows what regenerating gives. Before,
  the request failed.
- **Regenerate** on a week's page waits if another generate is already
  running for the station (a week started from the station page, say)
  and then does its own week. Before, it took that other job's finishing
  as its own week being done.

## [1.11.0] - 2026-10-30

### Added

- **Songs view on a week's page.** A Songs | Table switch (remembered)
  lists the week in playing order under the station's section names.
  Each song shows the rule that put it there in plain words ("Next in
  order from NIGHT", "Shuffled from POP, no artist twice in 10") and
  why the engine picked it. Songs from a macro say which; songs picked
  by a rule that has since changed say so.
- **Change a song's rule from the week.** Click a song: every song made
  by the same rule is marked, and the rule panel opens. Change the
  rule's settings, strategy or source, and the week is previewed with
  the change, songs that differ marked against the week as saved. Save
  applies it to every week (the bar says so); Discard drops it.
  **Regenerate this week** then remakes the week with the saved rules.
  Changes not yet saved are kept for the next visit. Older versions of
  a week are read-only.
- The bar lists each unsaved change in plain words ("The day, rule 2:
  Picked from A"), each with **Undo**, and says how many of the week's
  songs it moves. Moving to another week keeps your changes and
  previews them on that week.

### Fixed

- Changing a macro's settings (in the station editor or from a week)
  now shows in the preview: the preview used to run with the macro's
  songs unchanged until you saved.

## [1.10.1] - 2026-10-30

### Changed

- The web UI runs on **Svelte 5** (from 4), with Vite 7 and the
  matching SvelteKit, vite-plugin-svelte, svelte-check and Testing
  Library. Existing pages run unchanged in Svelte 5's compatibility
  mode; new ones can use runes. npm audit goes from 19 advisories (7
  high) to 6 low, all in build tools.

### Fixed

- Settings › Station Server no longer replaces an address you typed
  while your saved settings were still loading.
- The Mac app keeps working back to macOS 11: the web UI is built for
  Safari 14 again (Vite 7 would have needed Safari 16), and the
  narrow-screen notice and the station form's Reset no longer use
  functions that need Safari 15.4.

## [1.10.0] - 2026-10-26

### Added

- **Send weeks straight to Station Server.** Settings › Station Server
  takes Station Server's address and link code (from its Settings ›
  Station Studio), with **Test**. Each station's page chooses the
  Station Server station it sends to; **Send to Station Server** on a
  week's page sends it, and **Also send each week when I export it to
  disk** sends each week as it's exported. Station Server answers with
  how many of the week's songs it has, any it can't find, and when the
  week goes on air. No shared folder is needed.
- **On Station Server**, on each station's page: whether it's on air
  there, the song playing, the week playing and the next, the weeks it
  has, and a warning (with **Send week N now**) when it has nothing
  after this week.

## [1.9.0] - 2026-10-25

### Added

- **A real Mac app.** The downloaded Mac app shows Station Studio in a
  window of its own (WebKit, no Chrome needed), with its own Dock icon
  and menus: About, Settings (⌘,), Check for Updates, Edit, Go
  (Stations ⌘1, Source pools ⌘2, New station ⌘N), Window and Help.
  Closing the window leaves Station Studio running, and clicking its
  Dock icon brings the window back, as with Apple Music. ⌘Q (or Quit at
  the foot of the sidebar) stops Station Studio. Downloads go to your
  Downloads folder and links to other sites open in your browser.
- A Station Studio already open in a Chrome window or browser tab says
  once that Station Studio now has a window of its own, with **Open
  it**. Turning off **Open in Station Studio's own window** in Settings
  goes back to the browser.

## [1.8.0] - 2026-10-25

### Added

- **Settings** page (sidebar, under Setup), laid out like Station
  Player's Settings › App: the version with **Check for updates** and
  **Update now**, **Start Station Studio in the background when I log
  in** (a LaunchAgent on a Mac, the Run key on Windows, an autostart
  entry on Linux), **Open in a window of its own**, **Tell me when a new
  version is out**, where your data is kept, and **Install as an app**
  (moved here from the foot of the sidebar). The two switches are kept
  in `app-settings.json` in the data folder.
- **Help** page (sidebar, under Setup): getting started, source pools,
  stations, making playlists, and the app itself.
- **Not now** on the new-version note in the sidebar hides it until the
  next version, as in Station Player. Turning off new-version notices
  hides the one showing.

### Fixed

- Start at login refuses to point at a copy still on the disk image
  (move it to Applications first), which would be gone after a restart.

## [1.7.1] - 2026-10-25

### Added

- **Install as an app** at the foot of the sidebar (in Chrome, Edge or
  Brave) gives Station Studio its own icon in the Dock or taskbar, as
  Station Player has, with a Dock menu (New station, Source pools).
  The window then opens as that app. Opened from the Dock while Station
  Studio isn't running, the window starts it and waits, through the
  `station-studio://start` link the Mac app and Windows setup register
  (`web/static/`: manifest, service worker, offline page).

### Fixed

- After **Quit**, the "Station Studio has stopped" screen covers the
  whole window again instead of showing behind the station cards.

### Changed

- GitHub Actions workflows use the Node 24 versions of the standard
  actions, clearing the "Node.js 20 is deprecated" warnings.

## [1.7.0] - 2026-10-25

### Changed

- **A fresh look, matching Station Player.** Dark by default (light
  when the computer is set to light), with the amber accent, a sidebar
  (Stations, Source pools, New station) and the stations shown as
  cards. Colours come from `web/src/lib/theme.css`; pages use its
  tokens instead of fixed colours. On a phone the sidebar becomes a
  bar along the top.
- In the app, the version, **Quit** and **Update now** sit at the foot
  of the sidebar instead of floating over the page.

### Fixed

- The new-version notice turns up on a page that's been open a while
  (the page looks again every 5 minutes), not only after a reload.
- A version check that fails (offline, GitHub down) is tried again
  within the hour instead of waiting a day.

## [1.6.1] - 2026-10-25

### Changed

- The app opens in a window of its own (no tabs or address bar) when
  Chrome, Edge or Brave is installed, as Station Player does, with its
  own browser profile in the data folder's `window/`. Otherwise it opens
  a browser tab as before; `STATION_STUDIO_TAB=1` always uses a tab.
  Quit closes that window.

## [1.6.0] - 2026-10-25

### Added

- **Station Studio as an app.** Mac `.dmg` (Apple Silicon + Intel)
  and Windows setup `.exe` downloads that carry their own Python and
  web pages, so no terminal, Python or Docker is needed
  (`packaging/`, built by `.github/workflows/studio-installers.yml`,
  released as `studio-v<version>` by
  `.github/workflows/publish-studio-app.yml`). Opening the app starts
  the server on 127.0.0.1:8001 and opens the browser; opening it
  again just opens the page.
- A bar on the page in the app with the version, **Quit**, and
  **Update now** when a newer `studio-v` release is out (checked once
  a day). The update is downloaded from the release, checked against
  GitHub's SHA-256 for that file, then the Mac app is swapped in place
  or the Windows setup runs silently, and the page reloads into the
  new version. Data in `~/.station-studio` is never touched.
- `station-studio app`: the same from a terminal (pip installs).
- `GET /api/app` says whether the server is the app.

### Changed

- In the app, exports default to the app-home's `exports/` folder
  (`STATION_STUDIO_EXPORT_DIR`), where Station Player looks, instead
  of `out/` under wherever the process started. A folder set on the
  page still wins; `serve` and Docker are unchanged.

## [1.5.0] - 2026-06-28

First public PyPI release. Everything since the `0.1.0` seed
commit is folded into this changelog by feature area; the
detailed slice history (per-commit) lives in
[DESIGN.md](DESIGN.md).

### Added

#### Engine

- 8 sampling strategies: `pick`, `window`, `weighted`, `mix`,
  `sequential`, `jingle`, `archive_ref`, `prev_ref`. Each
  module owns its candidate-selection + exclusion bookkeeping.
- Persistent named cursors (§14.30) with per-station reset
  cycles + cross-pool dedup via the `cross_pool_dedup_sources`
  rule.
- Byte-equality test harness: same template + same pools +
  same week + same seed = same trace, verified against
  committed PID-sequence JSON snapshots.
- iTunes XML export with stable Persistent IDs (§14.11)
  derived from `(slug, week, slot_index)`.

#### Visual block editor (§16.2)

- `/stations/{slug}/visualise` — drag-and-drop block editor
  rendering the template as section-grouped chips, colour-
  coded by source.
- Atomic + structural edits: chip retyping, macro patch +
  fanout (one edit applies to N expanded blocks),
  allowlist_sources chip-list editor, section CRUD, block
  move + resize + add + remove.
- Live preview: staged edits POST to `/api/stations/{slug}/jobs/preview`,
  generation runs off-thread via the §16.11 job-id transport,
  trace renders next to the canvas. Up to 13 follow-up
  promotions land alongside (recovery via localStorage,
  cross-tab sync, jump-to-chip from trace row, transactional
  all-or-nothing Save, per-strategy CSS diff classes,
  per-section + multi-week diff aggregates, semantic
  structural diff).
- Compare against saved (§16.2.7): "show what changed since
  Save" toggle in the trace pane with per-slot
  changed/added/removed/unchanged classification.
- Fork action (§16.2.8): deep-copy a station's template +
  sidecar under a new slug.

#### Trace versioning (§16.4)

- Non-destructive regen: every regeneration appends a new
  `PlaylistVersion`; `Playlist.trace_id` becomes a denormalised
  pointer to the current version.
- `?v=N` URL parameter selects any historical version in the
  trace viewer; picker dropdown lists every version
  oldest-first.
- Side-by-side trace diff (§16.4.t1) between any two
  versions OR between consecutive weeks (§16.23) — shared
  walker, two routes.
- Historical-version XML export (§16.4.t2), per-playlist
  retention cap (§16.4.t3), rollback button (§16.4.t4),
  operator-applied version tags (§16.4.t5), versioned
  disk filenames (§16.4.t6, opt-in per station).

#### Accessibility (§16.5)

- Codebase-wide ARIA pass: skip-link, focus-visible ring,
  `<main id="main-content">` landmark on every route.
- New `<ErrorBanner>` + `<StatusBanner>` components with
  role + aria-live semantics tied to severity.
- `@axe-core/playwright` CI gate at 4 routes (landing,
  wizard, station detail, trace viewer) — `serious` and
  `critical` violations fail CI.
- Per-field error association on the wizard: backend returns
  structured `{errors: [{field, message}]}` payload; frontend
  wires `aria-invalid` + `aria-describedby` on the tagged
  inputs.
- Codebase severity policy locked: assertive for hard-stop
  load failures, polite for every recoverable inline error.

#### Mobile / narrow-viewport (§16.20)

- 40rem breakpoint; pages stack to single-column below.
- `<NarrowScreenNotice>` component for the visualise editor
  (drag-and-drop is desktop-only).
- Tables rotate to cards via `data-label::before` pseudo-
  elements; SR users navigate by labelled card sections.
- Narrow-viewport axe smokes in CI at 375x812.

#### Disk-export prune (§16.16)

- `POST /api/playlists/export/prune` walks the configured
  output directory, classifies `.xml` files into 5 orphan
  reasons (unknown slug, unexpected filename, no Playlist
  row, no PlaylistVersion row, stray-at-root), reports them.
- Dry-run by default; `?confirm=true` deletes with
  canonicalize + TOCTOU re-lstat safety. `make
  prune-exports[-confirm]` for ops convenience.

#### Trace viewer (§16.18)

- Virtualisation via `content-visibility: auto` + per-row
  `contain-intrinsic-size` — Classics's 3,010-row trace
  renders without scroll lag, all interactions preserved.

#### Docs site (§16.15)

- MkDocs-Material site published at
  `https://raby.github.io/station-studio/` via GitHub Pages.
- Tutorial walkthrough ("your first station in 10 minutes").
- Reference: template grammar, strategies,
  auto-rendered API (Swagger UI from `app.openapi()`),
  auto-rendered CLI (`station-studio --help` for every
  subcommand).
- Architecture: 6 curated entry-point pages
  (engine-pipeline, trace-versioning, sidecar-db-as-truth,
  live-preview, test-pyramid, migration-policy).
- Dark-mode palette toggle, custom 404, per-page H1 smoke
  guard.

#### Install (§16.13)

- Three install channels:
  - **Docker** (`docker compose up --build`, persistent
    volume, multi-stage image ~312MB, non-root,
    healthchecked).
  - **Pip wheel** (`pip install dist/station_studio-*.whl`
    + `station-studio serve`).
  - **Dev clone** (`make dev`).
- `station-studio` CLI with 6 subcommands: `serve`, `import`,
  `seed`, `generate`, `export`, `backup`.
- CI release-blocker gates: `make wheel-smoke` (pip-installs
  the wheel into a temp venv, curls `/` + `/api/stations` +
  `/sources` for HTTP-200), `make image-smoke` (same against
  the docker image, push-to-main only).

### Notes

This is the first PyPI release. The trusted-publisher pipeline
(`.github/workflows/publish.yml`) is wired but requires
one-time PyPI UI setup (see
[CONTRIBUTING.md](CONTRIBUTING.md) → "Releasing to PyPI") before
a tagged release will publish.

[1.5.0]: https://github.com/raby/station-studio/releases/tag/v1.5.0
