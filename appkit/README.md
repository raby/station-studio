# station-appkit

What [Station Studio](https://github.com/raby/station-studio), Station
Player and Station Server share as desktop apps, so each is written once:

- **The new-version check** (`station_appkit.updates`): asks GitHub, at
  most once a day, for the app's newest release (`studio-v*`,
  `player-v*`, `server-v*`). Only release names are fetched.
- **The self-updater** (`station_appkit.selfupdate`): Update now in the
  downloaded Mac and Windows apps. The new version's installer is used
  only when its size and SHA-256 match what GitHub publishes for that
  file, and only from the project's own releases.
- **The app window** (`station_appkit.window`): a Chrome, Edge or Brave
  app window with its own profile, or a browser tab; and on the Mac
  (`station_appkit.macwindow`, needs PyObjC) the downloaded app's own
  WebKit window, with its menus and Dock icon. Files the app hands over
  (an exported playlist, a play log) are saved to Downloads, and the
  menus bring the app back if the window ever shows something else.
  `reveal` shows a file the app wrote in Finder or File Explorer.
- **Start at login** (`station_appkit.login`): a LaunchAgent on the Mac,
  the Run key on Windows, an autostart entry on Linux; never from the
  disk image, and an entry left by another copy brought up to date.
- **Move to Applications** (`station_appkit.macmove`): opened from its
  disk image or Downloads, the downloaded Mac app offers to move itself
  into Applications and open again from there, as many Mac apps do; the
  page shows it in place of Update now until then.
- **Email** (`station_appkit.mail`): sending through the person's own
  email account (its SMTP server), with what went wrong in plain words:
  Station Server's alerts and Station Studio's emailed weeks.
- **Phone notifications** (`station_appkit.ntfy`): through ntfy, to a
  topic the person's phone subscribes to, with what went wrong in plain
  words: Station Server's alerts and Station Studio's scheduled weeks.
- **The log file** (`station_appkit.applog`): beside the app's data, kept
  to a few megabytes.
- **Saying why it couldn't start** (`station_appkit.startfail`): the
  downloaded app has no terminal, so when it can't start it says why in
  a dialog naming its log (or on stderr from a terminal). A helper the
  app started and waits for leaves why for the app to say, which it does
  as soon as the helper stops; started at login or by Update now, with
  nobody waiting, it says why itself.
- **The page's script** (`station_appkit.pagescript`): Station Player's
  and Station Server's pages keep their script as one file per part,
  served joined as `/app.js` with a source map back to the files; no
  build step. Two parts are this package's, the same in both pages
  (`station_appkit/page/`): `helpers.js` (making elements and icons) and
  `updates.js` (the new-version note, Settings' versions and Update
  now), which each page fits to itself with its `KIT`.

Each app describes itself once (`station_appkit.App`: its name, release
tag, port and so on) and passes that in. Standard library only.

It isn't meant for use outside these apps; it's published so they can be
installed with pip or pipx. MIT licensed.
