# Changelog

Station Player's releases: what each one changed for the people using
it. The newest is first. Each release's notes on GitHub, and what
Update now says about a new version, come from here, so a release
needs its section before it can go out (see CONTRIBUTING, "Releasing").

## [Unreleased]

## [0.35.0] - 2026-12-28

Arrange the tuner and give it bands, like a radio's FM and AM, with text that's easier to read and a tuner screen readers can use.

### Added

- Arrange the tuner: drag a station's name along the dial to move it,
  or across the dial to put its name on the other side. Settings ›
  Radio lists your stations in order, to drag or move with arrows, with
  Above, Below or Automatic (taking turns, as before) for each name.
  Moving a station moves it on the Radio page and its number key too.
- Bands on the tuner, like a radio's FM and AM buttons: tick tags as
  bands in Settings › Radio, and a band switch on the tuner moves
  between their dials, each the stations with that tag, and All. The
  number keys tune within the band, and choosing one shows its cards,
  in step with the tag buttons.

### Fixed

- Screen readers met the tuner as a slider with the station names'
  buttons inside it, which a slider can't hold: the names are beside the
  slider now, so both are read as what they are.
- Small text that was too faint to read easily (section headings, the
  version, durations, hints) is a little stronger in both themes, and
  the light theme's orange a little deeper, so all text has the contrast
  WCAG asks for (4.5:1).

## [0.34.0] - 2026-12-26

Ambient mode's trees are softer firs, and the downloaded app says why when it can't start.

### Changed

- Ambient mode's trees are firs now: the Stream scene's woods, three
  rows deep, and the Night scene's pines have drooping tiers and soft
  points, where both were rows of sharp triangles that looked more like
  jagged mountains.

### Fixed

- When the downloaded app can't start (something else has its port, or
  something goes wrong as it starts), it says why in a dialog, with
  where its log is, instead of only in the log, also when it starts at
  login or after Update now. On a Mac, where the app starts a helper,
  that's said as soon as the helper stops, not after waiting out a
  minute or more.

## [0.33.0] - 2026-12-18

A shooting star and a small surprise in every ambient scene, Settings opening on General, and help for station makers.

### Added

- Ambient mode: the odd shooting star crosses the night sky, and every
  scene now has a small surprise of its own, now and then, for anyone
  who stays a while. With reduced motion on, scenes stay still as
  before.
- Help › Radio points station makers to a new page on the docs site,
  Get your station into Station Player: adding it by its link, being
  found in Discover through Radio Browser, and showing what's on with
  Station Server.

### Changed

- Settings opens on General (it was App, the last tab), with this version
  and updates, Start at login, Appearance and the studio tools; Backup is
  now last. The Mac app's Settings… and Check for Updates… open it too.

## [0.32.0] - 2026-12-13

Discover in sections, with news, music and sport stations to play straight away, a tidier Home, and dark by default.

### Fixed

- In a window between 760 and 1000 pixels wide, the player bar's Sleep
  and volume no longer run into the play buttons.

### Changed

- Dark is the default appearance: Station Player opens dark unless an
  appearance was chosen in Settings › App › Appearance, where Match the
  computer is still one of the choices.
- Home: "Your favourite stations" (was "Your stations"), the Rebirth
  picks under "Rebirth exclusives" (was "From Rebirth"), and All
  stations and Open Discover beside their headings rather than across a
  wide window from them.
- Discover, on Home and its own page, is in sections under their own
  headings: the best liked News and talk, Music and Sport stations in
  your country, a row each to play straight away, each with a way onto
  the globe; and on Home, a Search box.

## [0.31.0] - 2026-12-05

Back up Station Player's settings as one file, and restore them here or on another computer.

### Added

- Settings › Backup: download a backup of Station Player's settings (your
  music folders and playlists, radio stations, alarms, how it plays and
  looks) with My playlists and the stations' logos, as one file, and
  restore from one, on this computer or another. Restoring says what's
  in the backup first, and saves what's here as a backup before
  replacing it, so it can be undone; the player carries on without a
  restart. The phone remote's link is left out unless you tick Include
  passwords.

## [0.30.0] - 2026-12-01

Opened from its disk image, the Mac app offers to move itself into Applications.

### Added

- On a Mac, opening Station Player from its disk image or the Downloads folder
  asks whether to move it into Applications, as most Mac apps do: Move
  and Reopen puts it there (replacing an older copy, which goes in the
  Trash), ejects the disk image and opens it again from Applications.
  Station Player's app menu has Move to Applications… for later.
- Until it's moved, a new version's note offers Move to Applications in
  place of Update now, which couldn't work from the disk image.

### Changed

- The Mac disk image shows the app and the Applications folder side by
  side, with an arrow from one to the other and what to do.

## [0.29.0] - 2026-11-30

Choose light, dark or match the computer, in Settings › App.

### Added

- Settings › App › Appearance: Station Player can match the computer (as
  before, and still the default), or always be light or always dark. It's
  kept with the player, so its own window, a browser tab and the mini
  player agree, and it applies before the page is drawn.

## [0.28.0] - 2026-11-29

Your settings now stay with Station Player rather than with the
browser, so its own window and a browser tab agree.

### Changed

- Crossfade, volume levelling, the clock face, the page it opens on,
  shuffle and repeat are kept with Station Player, in its settings
  file, instead of in the browser. Station Player's own window and a
  browser tab now share them, a window you come back to picks up a
  change made in another, and clearing browser data no longer loses
  them. Your settings from before move across the first time you open
  this version. Volume stays per window.

## [0.27.0] - 2026-11-27

### Added

- When a new version is out, What's new under the notice says what it
  changes (and what any versions in between changed), from its release
  notes.

## [0.26.0] - 2026-11-27

### Added

- Help › Report a problem: a button that opens a new GitHub issue with
  this copy's version, how it was installed and your computer already
  filled in, and where Station Player's log file is.

### Fixed

- A window left open now says when a new version is out, within a
  second or two of Station Player finding it, instead of the next time
  the window is opened.

## [0.25.0] - 2026-11-24

### Added

- The tuner numbers its stations 1, 2, 3… along the dial, like a car
  radio's presets, and the number keys tune to them (0 is the tenth).
  With lots of stations, only 1, 5, 10… show, and the one you're tuned
  to.
- Help › The other Station apps: what Station Studio and Station Server
  are for, buttons that open them when they're installed on this
  computer, and the docs site's "Which app do I need?".

### Changed

- Ambient › Fire is calmer: it flickers at half the speed and half as
  much, so it smoulders. The night sky's stars twinkle more gently too.

## [0.24.4] - 2026-11-22

### Fixed

- Station Player closes the web responses it has finished with, even
  the errors it only notes and carries on from, rather than leaving
  them for Python to tidy up.

## [0.24.3] - 2026-11-21

### Fixed

- In the Mac app, a download saves to your Downloads folder instead of
  opening in the window, and the menus always bring the window back.

## [0.24.2] - 2026-11-08

### Fixed

- Leaving night mode straight away (a quick second click, or a key) no
  longer leaves the window full screen on a hidden clock.
- Night and ambient mode let the screen sleep again when they close,
  and keep it awake again after the page has been hidden (a locked
  screen, another app over the window).

## [0.24.1] - 2026-11-08

### Changed

- Start at login and the log file work the same way as in Station
  Studio and Station Server. An entry made by another copy or an older
  version is rewritten to start this one, and it's never set up from
  the disk image.

## [0.24.0] - 2026-11-08

### Changed

- The update check, Update now and the app window are shared with
  Station Studio and Station Server, so a fix to one reaches all three.

## [0.23.2] - 2026-11-01

### Fixed

- Pausing while a station is still connecting keeps it paused, instead
  of it starting to play once it connects.
- Starting no longer waits on the computer's network name being looked
  up.

## [0.23.0] - 2026-10-30

### Added

- Ambient: Rain, Stream, Night and Fire scenes, and foam on the waves.
  Each scene plays a real recording, crossfading each time round, with
  its credit shown.
- Mini player: the player bar pops out into a small window that stays
  on top (in Chrome and Edge; in the Mac app, View › Mini Player), and
  goes back.

## [0.22.0] - 2026-10-30

### Added

- The tuner shows each station's logo beside its name, with a short
  line to its spot on the dial. When names would touch, only the logos
  show.
- Discover: a Sport switch on the globe, a "Sport around the world"
  tile on Home and Discover, and a sport chip in the list.

## [0.21.0] - 2026-10-29

### Added

- A new window opens on the Radio page. Settings › App › Open on can
  make it Home instead.

### Changed

- Home: a station's tile shows Play on hover and Pause while it plays,
  and a second click pauses it.
- Discover opens on the globe. The first tap on a dot names it and puts
  it first in the list, and a second tap plays it.
- The tuner's static between stations is louder, over a low valve-set
  hum, and its names and numbers are bigger.

## [0.20.0] - 2026-10-27

### Added

- Station logos: Find logo asks a station's what's-on feed, then its
  own Station Server, then Radio Browser. A station with a Station
  Server feed and no logo takes the feed's by itself.

## Earlier versions

0.1.0 to 0.19.2 (15 to 27 October 2026) are in
[the GitHub releases](https://github.com/raby/station-studio/releases?q=player)
and the commit history.
