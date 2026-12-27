// ---------- help ------------------------------------------------------------------

const HELP_TABS = [
  ["start", "Getting started", "play"],
  ["onair", "On air", "radio"],
  ["live", "Live shows", "mic"],
  ["stream", "Streaming", "tower"],
  ["icecast", "Icecast & SHOUTcast", "globe"],
  ["unattended", "Unattended", "power"],
  ["new", "What's new", "bell"],
  ["trouble", "Problems", "alert"],
];

// Help diagrams: our own fixed SVG, coloured from the theme (.dg-* in style.css).
const DG = {
  box: (x, y, w, h, title, sub, cls = "") => `<g class="dg-node ${cls}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10"/>`
    + `<text x="${x + w / 2}" y="${y + (sub ? h / 2 - 3 : h / 2 + 5)}" class="dg-title">${title}</text>`
    + (sub ? `<text x="${x + w / 2}" y="${y + h / 2 + 15}" class="dg-sub">${sub}</text>` : "") + "</g>",
  arrow: (x1, y1, x2, y2, label, dy = -8, cls = "") => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="dg-line ${cls}" marker-end="url(#dg-arrow)"/>`
    + (label ? `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 + dy}" class="dg-label">${label}</text>` : ""),
};
function diagram(height, body, caption) {
  const fig = el("figure", { class: "diagram" });
  fig.innerHTML = `<svg viewBox="0 0 720 ${height}" role="img" aria-label="${caption}"><defs><marker id="dg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="dg-head"/></marker></defs>${body}</svg>`;
  fig.append(el("figcaption", {}, caption));
  return fig;
}
const DIAGRAMS = {
  journey: () => diagram(250,
    DG.box(10, 30, 120, 56, "Music", "this week's playlist")
    + DG.arrow(130, 58, 180, 58)
    + DG.box(180, 22, 160, 72, "Station Server", "this computer, port 8000", "dg-accent")
    + DG.arrow(340, 58, 420, 58, "port 8000", -10)
    + DG.box(420, 30, 120, 56, "Router", "81.150.147.206")
    + DG.arrow(540, 58, 580, 58)
    + DG.box(580, 30, 130, 56, "Internet", "listeners anywhere")
    + DG.arrow(260, 94, 260, 168)
    + `<text x="268" y="135" class="dg-label dg-left">same Wi-Fi: straight here</text>`
    + DG.box(170, 168, 180, 56, "Listeners at home", "192.168.1.20:8000")
    + DG.box(510, 168, 200, 56, "Phones, speakers, website", "rebirth.duckdns.org:8000")
    + DG.arrow(645, 86, 645, 168),
    "Station Server is the server: it plays the music and sends it to every listener itself. Listeners outside come in through the router."),
  forward: () => diagram(200,
    DG.box(10, 20, 170, 60, "A listener asks for", "rebirth.duckdns.org:8000")
    + DG.arrow(180, 50, 260, 50, "DuckDNS")
    + DG.box(260, 20, 170, 60, "81.150.147.206:8000", "the router's address")
    + DG.arrow(430, 50, 520, 50, "port forward")
    + DG.box(520, 20, 190, 60, "192.168.1.20:8000", "this computer", "dg-accent")
    + `<text x="345" y="120" class="dg-sub">The router only knows where to send it because port 8000 is forwarded to this computer:</text>`
    + `<text x="345" y="142" class="dg-sub">Open port in Settings › Internet does that (UPnP), or set it in the router's own settings.</text>`
    + `<text x="345" y="170" class="dg-sub">DuckDNS just turns the name into the router's address, and follows it when it changes.</text>`,
    "From a name to this computer: DuckDNS finds the router, the port forward finds this computer."),
  upload: () => {
    const w = 700, share = 0.7;
    let body = `<rect x="10" y="30" width="${w}" height="44" rx="8" class="dg-track"/>`
      + `<rect x="10" y="30" width="${w * share}" height="44" rx="8" class="dg-fill"/>`;
    for (let i = 1; i < 14; i++) body += `<line x1="${10 + i * w * share / 14}" y1="34" x2="${10 + i * w * share / 14}" y2="70" class="dg-tick"/>`;
    body += `<text x="${10 + w * share / 2}" y="57" class="dg-title dg-on-fill">Listeners: 128 kbps each</text>`
      + `<text x="${10 + w * share + w * (1 - share) / 2}" y="57" class="dg-title">Rest of the house</text>`
      + `<text x="10" y="20" class="dg-sub dg-left">10 Mbps upload</text>`
      + `<text x="${10 + w * share / 2}" y="100" class="dg-sub">70%: 7,000 kbps ÷ 128 kbps = about 54 listeners</text>`
      + `<text x="${10 + w * share + w * (1 - share) / 2}" y="100" class="dg-sub">30% kept free</text>`;
    return diagram(120, body, "Every listener takes the stream's bitrate from the upload, all the time they're listening.");
  },
  choose: () => diagram(220,
    `<text x="10" y="22" class="dg-sub dg-left">This computer (free; listeners limited by the upload)</text>`
    + DG.box(10, 34, 170, 52, "Station Server", "", "dg-accent")
    + DG.arrow(180, 60, 300, 60, "one stream each")
    + DG.box(300, 34, 130, 52, "Router")
    + DG.arrow(430, 60, 560, 60, "54 listeners")
    + DG.box(560, 34, 150, 52, "Listeners")
    + `<text x="10" y="134" class="dg-sub dg-left">A hosted SHOUTcast or Icecast server (a monthly fee; hundreds or thousands of listeners)</text>`
    + DG.box(10, 146, 170, 52, "Station Server", "", "dg-accent")
    + DG.arrow(180, 172, 300, 172, "one stream")
    + DG.box(300, 146, 130, 52, "Hosted server")
    + DG.arrow(430, 172, 560, 172, "any number")
    + DG.box(560, 146, 150, 52, "Listeners"),
    "Both work from the same Station Server: Edit › Server › Type switches between them."),
};

// Help › Icecast & SHOUTcast: test any server, without a station or going
// on air. Kept here so the page can redraw without losing what's typed.
const TESTER = { kind: "icecast", host: "", port: "8000", mount: "/radio", sid: "1", password: "", busy: false, result: null, error: "" };

function serverTester() {
  const t = TESTER;
  const box = el("div", { class: "tester" });
  const input = (key, attrs = {}) => el("input", { value: t[key], autocomplete: "off", spellcheck: "false",
    oninput: (e) => { t[key] = e.target.value; }, ...attrs });
  async function run() {
    t.busy = true; t.result = null; t.error = ""; fill();
    try {
      t.result = await api("/api/check/diagnose", { server: buildServer({ kind: t.kind, host: t.host.trim(), port: t.port.trim(), mount: t.mount.trim() || "/", sid: t.sid.trim() }), password: t.password });
    } catch (e) { t.error = e.message; }
    t.busy = false; fill();
  }
  function fill() {
    const kind = el("select", { onchange: (e) => { t.kind = e.target.value; t.result = null; t.error = ""; fill(); } },
      ["icecast", "shoutcast"].map((k) => el("option", { value: k, selected: t.kind === k }, k === "icecast" ? "Icecast" : "SHOUTcast")));
    box.replaceChildren(...[
      el("div", { class: "form" }, el("div", { class: "grid" },
        el("label", {}, "Type", kind),
        el("label", {}, "Address", input("host", { placeholder: "stream.example.com or 81.150.147.206" })),
        el("label", {}, "Port", input("port", { inputmode: "numeric" })),
        t.kind === "icecast" ? el("label", {}, "Mount", input("mount", { placeholder: "/radio" }))
          : el("label", {}, "Stream number (DNAS 2)", input("sid", { inputmode: "numeric" })),
        el("label", {}, "Source password", input("password", { type: "password" }))),
      el("div", { class: "actions" }, btn(t.busy ? "Testing…" : "Test this server", "refresh", run, "btn small"))),
      t.error ? el("div", { class: "errors" }, t.error) : null,
      t.result ? diagnosisList(t.result) : null,
    ].filter(Boolean));
  }
  fill();
  return box;
}

function renderHelp() {
  const p = (...t) => el("p", { class: "help" }, ...t);
  const h2 = (t) => el("h2", { class: "spaced" }, t);
  const list = (...items) => el("ul", { class: "help steps" }, items.map((i) => el("li", {}, i)));
  // Getting started › Report a problem: a new GitHub issue with this
  // copy's version and computer filled in, and where the log file is.
  const reportHelp = () => {
    const r = S.state && S.state.report;
    if (!r) return [];
    return [
      h2("Report a problem"),
      p("Something not working, or not as it should? Report it on GitHub, where Station Server is made. The button opens a new report with this copy's version and your computer already filled in: say what happened, what you expected, and how to make it happen again. You'll need a free GitHub account."),
      r.log_file
        ? p("If something went wrong, the log file helps: have a look before you attach it, as it lists the names of files and folders Station Server has used. It's ",
            el("code", { class: "log-path", "data-testid": "log-file" }, r.log_file), ".")
        : p("This copy writes its log in the terminal it was started from: copy what it says there."),
      p(`The report says: ${r.app} ${r.version}, ${r.installed}, on ${r.system}, Python ${r.python}.`),
      el("div", { class: "actions" },
        el("a", { class: "btn primary", href: r.issue_url, target: "_blank", rel: "noopener" }, "Report a problem")),
    ];
  };
  const pages = {
    start: () => [
      el("h2", {}, "What it does"),
      p("Station Server plays a station-studio playlist in real time and sends it straight to your SHOUTcast or Icecast server with each song's title. It replaces iTunes playing out of the headphone jack, the loopback cable, and Winamp with its SHOUTcast plugin. Nothing else playing on this computer reaches the broadcast, and one computer can run several stations."),
      h2("Setting up a station"),
      p("Add a station. Its settings are in tabs:"),
      list(
        "Station: its name, station-studio's exports folder for it (each week is played in turn; leave it blank if Station Studio sends the weeks), the music folders, and a fallback to play if the music can't be read.",
        "Server: the server's address, port and source password (the ones in Winamp's SHOUTcast plugin), and a spare test stream to rehearse on. Test connection checks them. Or choose This computer, and Station Server is the server itself (Help › Streaming).",
        "Playback: evening out the volume, the crossfade, when the week starts, and jingles.",
        "Shows: recordings or playlists that go out at set times.",
        "Live shows: presenters going live from their own encoder."),
      p("Then Save and Go on air. A SHOUTcast server takes one source at a time: stop Winamp's SHOUTcast plugin before going on air, or the server refuses Station Server."),
      h2("Switching over from Winamp"),
      el("ol", { class: "help steps" },
        el("li", {}, "On the station's computer, install Station Server, copy the music onto it, and turn on Settings › General › Start Station Server when I log in."),
        el("li", {}, "Add the station: its exports folder and music folders, and in Edit › Server the live server's address, port and source password. Under Test stream, enter a spare stream: another port of the server, or stream 2 of a SHOUTcast 2 server."),
        el("li", {}, "Set up Settings › Alerts, and a fallback folder in Edit › Station."),
        el("li", {}, "Press Ready check on the station's page and fix anything marked ✕."),
        el("li", {}, "Press Rehearse. The station plays to the test stream while Winamp carries on as normal. Press Listen, or open the test stream in a player, and check the songs, their titles and the levels. Nothing goes in the play log."),
        el("li", {}, "When it sounds right: stop Winamp's SHOUTcast plugin (and close iTunes), then press Go live. Listeners hear a short gap."),
        el("li", {}, "Keep Winamp and iTunes installed, closed, for a week or two. To go back: Take off air here, then start Winamp's plugin again.")),
      p("If going on air says something else is already sending to the server, Winamp's plugin (or another copy of Station Server) is still connected: a server takes one source at a time."),
      h2("Weeks straight from Station Studio"),
      p("Instead of exporting each week to a shared folder, Station Studio can send it here over the network. Turn on Settings › Station Studio: it shows this computer's address and a link code. In Station Studio, enter them in Settings › Station Server, then on each station's page choose the station here it sends to."),
      list(
        "Send to Station Server on a week's page sends it; or tick Also send each week when I export it to disk, on the station's page.",
        "Each week is checked and kept in the station's folder of weeks (Station Server makes one in its own weeks folder if the station has none), where it waits for its week like an exported week. Sending the week on air again replaces it within a minute, after the playing song.",
        "Station Studio is told how many of the week's songs this computer has, and lists any it can't find.",
        "The station's page in Station Studio shows whether it's on air here, the song playing, the weeks it has, and warns when it has nothing after this week."),
      h2("Where things come from"),
      p("The station's page says where its weeks come from (the weeks Station Studio sends, or an exports folder), with the week playing now, when the next goes on and any after that, and says when there's nothing after this week. It also says where the station's music is found on this computer."),
      p("Each week names its songs where they are on Station Studio's computer. Keep the music on this one in the same place, or anywhere in one of the station's music folders (Edit › Station), where songs are found by name, with their album and artist folders when names repeat. Music from a Mac played on a PC: a path rewrite (/Users/rob/Music = D:/Music) points them all at their new place in one go. Songs that still can't be found are left out, and listed on the station's page."),
      h2("Two stations on one computer"),
      p("Add a station for each. They run side by side, each with its own playlist, server, clock and play log, and go on and off air separately: for example Rebirth Classics to port 8000 and Rebirth Radio to port 8002 of the same server, or each to a different server altogether. The sidebar shows each one's state, a microphone while a presenter is live, and headphones on the one you're listening to: Listen plays one station at a time, and Stop listening at the foot of the station list stops it from any page. If both take live shows, each needs its own live shows port, like 8010 and 8020."),
      h2("The other Station apps"),
      p("Station Server is one of three apps, each installed on its own."),
      list(
        "Station Studio makes the station's playlists, week by week, from your music, and sends them here (Weeks straight from Station Studio, above).",
        "Station Player plays radio and music. Give it this station's What's on feed (Settings › Website) and it shows what's on now and next."),
      p("The buttons open them when they're installed on this computer. Which app do I need? on the docs site says what each is for, with the downloads."),
      el("div", { class: "actions" },
        el("a", { class: "btn", href: "station-studio://open" }, "Open Station Studio"),
        el("a", { class: "btn", href: "station-player://open" }, "Open Station Player"),
        el("a", { class: "btn", href: "https://raby.github.io/station-studio/which-app/", target: "_blank", rel: "noopener" }, "Which app do I need?")),
      ...reportHelp(),
    ],
    onair: () => [
      el("h2", {}, "The station's page"),
      list(
        "The pill at the top says whether it's on air, rehearsing, trying again or off. Below it: the song playing (or the show, or the presenter), how many are listening, how much it was levelled by, the playlist and next week's.",
        "The running order shows what's coming and when, with shows in their places.",
        "Skip fades the song out over at most 2 seconds and plays the next. Listen plays the broadcast exactly as it goes to the server.",
        "Ready check runs through everything the station needs (ffmpeg, the playlist, the server, the test stream, the fallback, jingles, live shows, start at login, alerts) and says what to fix.",
        "Rehearse plays the station to the test stream, so you can listen before going live; Go live switches it to the real server. A rehearsal doesn't go in the play log."),
      p("The listener count is as the server counts them: listeners to a relay (such as a hosted SHOUTcast account relaying the station) aren't included."),
      h2("The week's clock"),
      p("Following the clock, the first track plays at the start of the week (Monday 00:00 unless you change it in Edit › Playback) and the rest follow by their lengths. A restart picks up where the station should be."),
      p("Next week's export can be made any time: it waits, and goes on at the start of its week (the station's page says when). A week exported late, after its week has begun, goes on within a minute, after the playing track. Exporting the week on air again picks up the changes the same way."),
      h2("Levels and gaps"),
      p("With Even out the volume on, each track is played at about the same loudness: from its ReplayGain or Sound Check tags, or, for a track without them, from measuring it. Station Server measures every track once, in the background and gently (the coming tracks first), and remembers the results. Measuring also finds the silence at the start and end of each track, which is then left out, so songs follow on without dead air. Until a track has been measured it plays as it is."),
      h2("Crossfades and jingles"),
      p("Edit › Playback › Crossfade fades the end of each song out under the start of the next, over 1 to 10 seconds (Off plays them one straight after the other). A track that fades out by itself sounds best with 2 to 4 seconds."),
      p("Edit › Playback › Jingles plays one of a folder of jingles or station idents after every few songs, in a shuffled order, each once before any plays again. The song before fades out under the jingle; the next song starts as the jingle ends. Jingles aren't played during shows, live shows or the fallback and don't go in the play log; while one plays, the server shows the station's name as the title."),
      p("The week's clock allows for both, so the running order's times and a restart still land in the right place."),
      h2("Shows at set times"),
      p("Edit › Shows pins a show to times in the week, like Saturday 20:00. A show is a recording, a playlist, or a folder of recordings played in name order. It starts exactly on time (cutting the song playing) or after that song. When it ends, the music comes back where the week's clock says, so the running order's times stay right. After a restart part-way through a show, the station joins the show where it should be. Shows apply as soon as you save, even on air."),
      h2("On your website"),
      p("Settings › Website shows each station's song on now, what's coming up (with times) and what's just played on your website, in a box you embed (on Wix: Add › Embed code › Embed a site). Station Server publishes it to a small free GitHub Pages site of its own: Settings › Website has the steps, and the address to give your website for each station. While a presenter is live, the box shows their name; off air, it says so. Station Player shows it on the station's card too: paste the station's feed address (Settings › Website, under its widget address) into the station's What's on box."),
      p("It's published about once an hour, and within a couple of minutes of anything changing what's on (a skip, a restart, a show, a live show, going off or on air). The box works out the song on now from the times, so it stays right in between. A rehearsal isn't shown. The page with every station is at the site's own address."),
      h2("The play log"),
      p("Every track each station plays is logged, live shows included. Play log downloads a station's plays between two dates as a spreadsheet, ready for a PRS for Music or PPL return. Plays under 30 seconds aren't counted."),
    ],
    live: () => [
      el("h2", {}, "Setting up"),
      p("Turn on Edit › Live shows and set a port (8010 unless you choose another). Add each presenter with their own password: their name shows on the station's page when they're live, and goes in the play log and the recording's name, whatever their encoder calls itself. One can be removed without giving the others a new password. A shared password works too, for anyone you haven't added. Presenters you add or change can go live straight away, even while the station is on air."),
      p("While the station is on air, a presenter's encoder connects to this computer as if it were the station's server. The song playing fades out under them and they're live, with the song titles their encoder sends. When they disconnect, the music fades back in where the week's clock says. A show due while they're live is left out. One presenter at a time: a second is turned away."),
      h2("The presenter's encoder"),
      list(
        "BUTT: Settings › Main › Server › Add. Type Icecast, Address this computer's address, Port 8010, Password their password, Mountpoint live, User source. (Or Type SHOUTcast, with the address, port and password.)",
        "Mixxx: Options › Live Broadcasting. Type Icecast 2, the same details, Login source.",
        "Winamp's SHOUTcast plugin: the address, port and password."),
      p("Presenters at home connect over the internet: on the router at the station, forward the port and the one above it (8010 and 8011) to this computer, as for the SHOUTcast server, and give presenters the station's internet address. Allow Station Server through the firewall when Windows or macOS asks. The Ready check shows the address to use on this network."),
      h2("Their volume"),
      p("With Even out presenters' volume on (Edit › Live shows), a presenter who's too quiet or too loud is brought towards the music's loudness as they go, lifting a quiet one by up to about 18 dB. It adds 2 to 3 seconds' delay, so the music keeps playing until their sound is ready and the hand-over has no gap."),
      h2("While they're live"),
      p("The station's page shows who's live, the title they've sent, since when and where from. End live show takes them off air; their encoder will try to reconnect, so they're kept off for two minutes. It works from Phone access too. If a presenter's connection drops, the music comes back after 10 seconds. After 5 wrong passwords in 5 minutes, that address is kept out for a few minutes."),
      p("What they play goes in the play log by the titles their encoder sends (or as one Live show entry if it sends none). Each show is recorded, exactly as their encoder sent it, in Station Server's recordings folder (the Ready check says where; about 60 MB an hour at 128 kbps); turn that off in Edit › Live shows."),
    ],
    unattended: () => [
      el("h2", {}, "Running unattended"),
      p("Turn on Settings › General › Start Station Server when I log in. After a restart, a power cut or Windows updates, it starts in the background and the stations that were on air go back on air. Closing this window leaves them on air; Quit takes them off."),
      p("While a station is on air the computer doesn't go to sleep by itself (the screen can still turn off). If the server can't be reached, or the music's drive isn't there yet, the station shows Trying again… and keeps trying until it's on air; it does the same if the broadcast ever fails."),
      p("For a computer nobody is at, after a power cut: set it to switch itself back on when the power returns (a setting in the BIOS, often called Restore on AC power loss), and let Windows sign in by itself, since Station Server starts when you sign in. Also check Windows Update's active hours, so restarts happen when it suits you."),
      h2("Alerts"),
      p("Settings › Alerts tells you, on your phone (with the free ntfy app) or by email, when a station has been off air, can't reach its server, or is playing silence or its fallback for a few minutes, and again when it's back. Tick Tell me when a presenter goes live to hear when a live show starts and ends, too. Send a test checks it reaches you. Station Server can't tell anyone if the computer itself is off or offline: a free outside uptime check of the stream covers that."),
      h2("Phone access"),
      p("Settings › Phone access lets a phone or another computer on the same network see the stations, listen, put them on or off air and end a live show, with a password. Changing settings stays on this computer."),
      h2("Backing up, and moving to another computer"),
      p("Settings › Backup downloads a backup: one file with Station Server's settings, its stations, their logos and the weeks Station Studio sent. Not the music, play logs or recordings. Passwords (the stations' source and presenters' passwords, and the other settings' passwords and tokens) are left out unless you tick Include passwords: then anyone with the file can read them, so keep it somewhere safe."),
      p("Restore from a backup… says what's in the one you choose before anything changes. Take every station off air first: restoring replaces the settings, stations, logos and Station Studio's weeks with the backup's, after saving what's here as a backup in Station Server's backups folder, so you can go back, and leaves the stations off air. Passwords the backup left out are kept from this computer for the same stations; any still missing are listed to enter again."),
      p("Moving to another computer? Copy the music across too, restore the backup there, and check each station's playlist and music folders (Edit › Station). Link Station Studio to the new computer, then take the stations off air on the old one before putting them on air on the new: a server takes one source at a time."),
      h2("Its own app, and new versions"),
      p("On a Mac, the downloaded Station Server has a window of its own, like Apple Music: closing the window leaves the stations on air, clicking its Dock icon brings it back, and its menus have Go, Settings (⌘,) and Quit (⌘Q). Right-click its Dock icon for Add a station and Play log."),
      p("Settings › General › Install as app gives Station Server its own icon in the Dock or taskbar, with Add a station and Play log on its menu. Opened from there when Station Server isn't running, the window starts it."),
      p("When a new version is out, a note at the foot of the sidebar offers Update now. Station Server downloads it from its GitHub page, checks it's the genuine file and restarts; stations that were on air go back on air. Settings › General has Check for updates, and can stop it asking GitHub."),
    ],
    stream: () => [
      el("h2", {}, "Streaming from this computer"),
      p("Station Server can be the station's server itself: listeners connect straight to this computer, with no SHOUTcast DNAS, Icecast or hosting needed, and nothing to pay."),
      DIAGRAMS.journey(),
      h2("Setting it up, step by step"),
      el("ol", { class: "help steps" }, [
        "Edit › Server: choose This computer as the type, a port (8000 keeps a DNAS's old links working) and the most listeners to allow. Check the port says whether it's free.",
        "Go on air (or Rehearse first). Listen, or open http://this-computer's-address:8000/ on a phone on the same Wi-Fi: it plays. The Ready check shows the address.",
        "Settings › Internet › Check my internet: it measures the upload and suggests how many listeners to allow, and its Use button sets that.",
        "Settings › Internet › Look at the router, then Open port. If the router won't, forward the port by hand (below).",
        "Optional: a DuckDNS name, so listeners have an address that doesn't change.",
        "Scan the “Away from home” code on Settings › Internet with a phone on mobile data (Wi-Fi off). If it plays, the world can hear it.",
        "Give listeners the address, and put it in the website's player and station directories.",
      ].map((t) => el("li", {}, t))),
      h2("Ports and the router"),
      p("At home, every device shares the router's one internet address. When a listener outside connects to that address, the router needs to know which computer to send them to: that's a port forward."),
      DIAGRAMS.forward(),
      list(
        "Most routers let Station Server set it up (UPnP): Settings › Internet › Open port. Close the port removes the forward again.",
        "By hand: open the router's settings (often http://192.168.1.1 or http://192.168.0.1; the address is on a sticker on the router), find Port forwarding (sometimes Virtual servers or NAT), and forward TCP 8000 (the station's port) to this computer's address.",
        "First give this computer a fixed address on the network (DHCP reservation, in the same settings), so the forward keeps pointing at it after a restart.",
        "Two stations streaming from here use two ports, like 8000 and 8002: forward both."),
      h2("A name that stays the same"),
      p("A home connection's address can change now and then (after the router restarts, say), which would break listeners' links. DuckDNS is free: sign in at duckdns.org, add a name like rebirth, and enter the name and token in Settings › Internet. Station Server tells DuckDNS this connection's address every few minutes, so http://rebirth.duckdns.org:8000/ always reaches the station."),
      h2("How many listeners"),
      p("Each listener takes the stream's bitrate from the internet connection's upload, for as long as they listen, and the rest of the house needs some too. Download speed doesn't matter here: it's the upload."),
      DIAGRAMS.upload(),
      el("table", { class: "help-table" },
        el("tr", {}, el("th", {}, "Upload"), el("th", {}, "64 kbps"), el("th", {}, "128 kbps"), el("th", {}, "192 kbps")),
        ...[5, 10, 20, 50].map((mbps) => el("tr", {}, el("td", {}, `${mbps} Mbps`),
          ...[64, 128, 192].map((kbps) => el("td", {}, String(Math.floor(mbps * 1000 * 0.7 / kbps))))))),
      p("Settings › Internet measures it for you. Set Most listeners a little under that; when it's full, the next listener is turned away rather than everyone stuttering. A lower bitrate (Edit › Server) fits more listeners."),
      h2("This computer or a hosted server?"),
      DIAGRAMS.choose(),
      p("Streaming from this computer is free and needs nothing else, and suits a station whose listeners fit in the upload. For more, send to a hosted SHOUTcast or Icecast server: Station Server sends it one stream and the host copies it to everyone. Switching is one setting, and old links keep working if the host uses the same address and port."),
      p("Or both: Edit › Server › Also send to sends the same live stream to a hosted server as well, so listeners can use either link. If the hosted server can't be reached, the stream from this computer carries on regardless."),
      h2("When it doesn't work"),
      list(
        "Plays on the Wi-Fi but not on mobile data: the port isn't forwarded, or is forwarded to another computer. Look at the router in Settings › Internet.",
        "The outside address (or the DuckDNS name) is refused from inside the house, but works on mobile data: many routers can't loop back to themselves. That's fine for listeners; at home, use this computer's own address (the Ready check shows it).",
        "Mac, \"macOS isn't letting Station Server reach the router\": quit Station Server and open it again from Applications, and choose Allow if macOS asks about your local network. If it's listed in System Settings › Privacy & Security › Local Network, turn it on. The router keeps the forward, so this is only needed once.",
        "Windows: when it asks whether Station Server may use the network, allow Private and Public. Otherwise Windows Security › Firewall › Allow an app through the firewall.",
        "\"No router on this network offers UPnP\": turn on UPnP in the router's settings, or forward the port by hand.",
        "The router's address isn't the one the internet sees: the internet provider shares one address between customers (CGNAT), so nothing outside can reach in. Ask the provider for a public IP address, or use a hosted server.",
        "\"Port 8000 is in use\": another program (an old DNAS, say) has it. Close that, or choose another port.",
        "Listeners turned away: the station is full. Settings › Internet suggests how many the upload can take."),
    ],
    icecast: () => [
      el("h2", {}, "Icecast and SHOUTcast"),
      p("Both are free server programs that listeners connect to. Station Server sends the station to the server once, and the server sends a copy to every listener. Use one when there are more listeners than this computer's upload can take, when the station's computer shouldn't carry them, or when you already have a hosted account (like Rebirth Radio's SHOUTcast at ZoeNetworks). Otherwise, This computer is simpler (Help › Streaming)."),
      DIAGRAMS.choose(),
      h2("Test a server"),
      p("Checks a server step by step without going on air: the address, the port, which kind of server it is, the password and the listener count, and says what to change when something's wrong. If something else (Winamp, say) is sending to it, the password isn't tried, so nothing is knocked off the air. A station's own server is tested the same way from Edit › Server › Test connection."),
      serverTester(),
      h2("Which is which"),
      el("table", { class: "help-table" },
        el("tr", {}, el("th", {}, ""), el("th", {}, "Icecast"), el("th", {}, "SHOUTcast DNAS")),
        el("tr", {}, el("td", {}, "Cost"), el("td", {}, "Free and open source"), el("td", {}, "Free to run; often rented from a host")),
        el("tr", {}, el("td", {}, "Runs on"), el("td", {}, "Mac, Windows, Linux (a Raspberry Pi will do)"), el("td", {}, "Windows, Linux, Mac")),
        el("tr", {}, el("td", {}, "Several stations"), el("td", {}, "One mount each, like /classics and /radio, on one port"), el("td", {}, "DNAS 2: stream numbers 1, 2, 3… on one port")),
        el("tr", {}, el("td", {}, "Station Server logs in with"), el("td", {}, "The source password (user name source)"), el("td", {}, "The source password, on the port above the listeners' one")),
        el("tr", {}, el("td", {}, "Listeners open"), el("td", {}, "http://address:8000/radio"), el("td", {}, "http://address:8000/"))),
      h2("Setting up Icecast yourself, free"),
      el("ol", { class: "help steps" },
        el("li", {}, el("b", {}, "Mac: "), "install Homebrew (brew.sh), then in Terminal: ", el("code", { class: "code" }, "brew install icecast"), ". Its settings are in /opt/homebrew/etc/icecast.xml (on an Intel Mac, /usr/local/etc/icecast.xml). Start it with ", el("code", { class: "code" }, "brew services start icecast"), ", which also starts it at login."),
        el("li", {}, el("b", {}, "Windows: "), "download the Windows installer from icecast.org and install it. Its settings are icecast.xml in the folder it installed to; start Icecast from the Start menu (or install it as a service, so it starts with Windows)."),
        el("li", {}, el("b", {}, "Linux or a Raspberry Pi: "), el("code", { class: "code" }, "sudo apt install icecast2"), " asks for the passwords as it installs; then ", el("code", { class: "code" }, "sudo systemctl enable --now icecast2"), "."),
        el("li", {}, "Open http://localhost:8000/ on that computer: Icecast's status page shows it's running.")),
      el("h3", {}, "The settings that matter in icecast.xml"),
      el("table", { class: "help-table" },
        ...[["<source-password>", "What Station Server (and any other source) logs in with. Change it from hackme."],
          ["<admin-password>", "For Icecast's own admin pages. Make it different from the source password."],
          ["<clients>", "The most listeners at once, across all mounts. Keep it within the upload (Settings › Internet suggests how many)."],
          ["<sources>", "How many stations (mounts) can send at once."],
          ["<port>", "In <listen-socket>: the port listeners and sources use, usually 8000."],
          ["<hostname>", "The address listeners use, like your DuckDNS name, so Icecast's own links point to the right place."]]
          .map(([k, v]) => el("tr", {}, el("td", {}, el("code", { class: "code" }, k)), el("td", {}, v)))),
      p("Restart Icecast after changing them (on a Mac, brew services restart icecast)."),
      el("h3", {}, "Then in Station Server"),
      list("Edit › Server: Type Icecast, the address of the computer running Icecast (localhost if it's this one), port 8000, a mount such as /classics (each station its own), and the source password.",
        "Test connection, then Rehearse or Go on air. Listeners open http://address:8000/classics.",
        "For listeners outside, forward Icecast's port on that computer's router as in Help › Streaming, and give it a DuckDNS name."),
      p("Icecast on a computer at home shares the same upload as This computer would, so it doesn't fit more listeners. For more, Icecast needs to run on a server with a big connection: a hosted Icecast account, or a cloud server (some providers have a free tier, such as Oracle Cloud's Always Free, though it takes some setting up)."),
      h2("SHOUTcast"),
      list("SHOUTcast takes the source one port above the listeners' port: with listeners on 8000, Station Server sends to 8001. Forward both on the router if it's at home.",
        "A DNAS 2 server can carry several streams on one port: stream 1 for the station, stream 2 as its test stream, say. Set the stream number in Edit › Server.",
        "A hosted account (like ZoeNetworks) gives the address, port and source password, and often a most-listeners limit. Enter those in Edit › Server; Test connection checks them."),
      h2("When the test says…"),
      list("“There's no server called…”: the address is misspelled, or the name has lapsed.",
        "“Nothing answers on port…”: the server isn't running, or uses another port. On a hosted account, check the port in its control panel.",
        "“No answer… within 6 seconds”: a firewall, or the router at the server's end isn't forwarding the port, or the address is wrong.",
        "“This is SHOUTcast, not Icecast” (or the other way round): change the Type in Edit › Server.",
        "“Port 8001 is closed”: SHOUTcast's source port isn't open or forwarded (for DNAS 2, check portlegacy= in its settings).",
        "“The server refused the password”: it's the source password Station Server needs, not the admin one.",
        "“Something is sending there now”: Winamp's SHOUTcast plugin or another Station Server is connected. A server takes one source at a time (per mount, on Icecast).",
        "“The listener count can't be read”: the server's status page is private. Station Server still streams; it just can't show how many are listening."),
    ],
    // From server/CHANGELOG.md (GET /api/whatsnew), fetched the first
    // time this page is opened.
    new: () => {
      if (S.whatsnew === undefined) loadWhatsNew();
      if (!S.whatsnew) return [p("Loading…")];  // on its way
      if (!S.whatsnew.length) return [p("Couldn't read what's new. Each release's notes are on GitHub."),
        el("div", { class: "actions" }, el("a", { class: "btn", href: "https://github.com/raby/station-studio/releases?q=server", target: "_blank", rel: "noopener" }, "Releases on GitHub"))];
      return [
        ...S.whatsnew.flatMap((r) => [
          h2(r.version === S.state?.version ? `${r.version} (this version)` : r.version),
          ...r.intro.map((t) => p(t)),
          ...r.groups.flatMap((g) => [g.heading ? el("h3", {}, g.heading) : null, list(...g.items)].filter(Boolean)),
        ]),
        p("Earlier versions are on GitHub, with every release's downloads."),
        el("div", { class: "actions" }, el("a", { class: "btn", href: "https://github.com/raby/station-studio/releases?q=server", target: "_blank", rel: "noopener" }, "Releases on GitHub")),
      ];
    },
    trouble: () => [
      el("h2", {}, "If something goes wrong"),
      p("If the server goes away, the station keeps playing and reconnects every few seconds. A track whose file can't be read is skipped. If none can be (the music's drive is missing, say), the station plays its fallback, a folder of jingles or songs set in Edit › Station, and then tries the playlist again; with no fallback it sends silence. The page says which. Tracks the playlist names but this computer can't find are listed under the station: add the folder they're in as a music folder."),
      p("Go live says something else is sending to the server? Winamp's plugin is probably still connected: stop it, then press Go live again. A presenter can't connect? Check the Ready check's Live shows row, the router's port forwarding and their password; after 5 wrong passwords in 5 minutes their address is kept out for a few minutes."),
      p("Station Studio can't reach Station Server? Check Settings › Station Studio is on, that Station Studio has the address it shows (with the port) and the current link code, and that the firewall lets Station Server accept connections on private networks. After 5 wrong codes, that address is kept out for a few minutes."),
      p("The website not changing? Settings › Website says if GitHub turned the token down (it may have expired: make a new one) or couldn't be reached. The site itself takes a minute or two to change after each publish. If the address says Not found, turn on GitHub Pages in the repository's Settings › Pages (Deploy from a branch, main)."),
      p("ffmpeg does the decoding and encoding. The downloaded app has its own; otherwise install it (macOS: brew install ffmpeg; Windows: winget install ffmpeg)."),
      p("Station Server keeps a log, station-server.log, with its settings, play logs and recordings in the .station-server folder in your home folder."),
      p("Asking for help? Copy diagnostics puts the version, each station's state and the end of the log on the clipboard, with passwords taken out, ready to paste into a message."),
      el("div", { class: "actions" }, btn("Copy diagnostics", "copy", copyDiagnostics, "btn")),
      S.diagnostics ? el("textarea", { class: "diagnostics", readonly: true, rows: 12 }, S.diagnostics) : null,
    ],
  };
  const tab = HELP_TABS.some((t) => t[0] === S.view.tab) ? S.view.tab : "start";
  return el("div", { class: "settings" },
    el("div", { class: "view-head" }, el("div", {}, el("h1", {}, "Help"))),
    tabBar("Help pages", HELP_TABS, tab, (id) => { S.view.tab = id; render(); }),
    tabPage(tab, el("section", {}, pages[tab]())),
  );
}

